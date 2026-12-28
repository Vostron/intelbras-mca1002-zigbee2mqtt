/**
 * Zigbee2MQTT external extension: tunnel of the Intelbras MFR 7000 lock over an EZSP adapter (`ember`).
 *
 * The lock talks on profile 0x0000, endpoint 0 -> 0, cluster 0x0FA0, which the stack takes for a ZDO
 * request it does not know. Two things keep it away from Zigbee2MQTT:
 *
 *  1. the NCP answers "not supported" and drops the message, unless the host sets
 *     SL_ZIGBEE_APP_HANDLES_UNSUPPORTED_ZDO_REQUESTS before the network comes up;
 *  2. zigbee-herdsman reads everything on profile 0x0000 as ZDO and fails to parse the tunnel.
 *
 * Extensions start after the network is up, so on the first start this one hooks the adapter
 * initialization, interrupts the start and makes Zigbee2MQTT start again, in the same process.
 *
 * It also does what the lock expects within seconds and cannot wait for the interview: it confirms
 * every message and answers the requests for the time. The meaning of the messages is in the
 * external converter `mfr7000.mjs`, which receives them as `raw` on cluster 4000 (0x0FA0).
 */

import herdsman from "zigbee-herdsman";

const {Zcl} = herdsman;

const NS = "mfr7000";
const API = Symbol.for("mfr7000.tunnel");
const RESTARTED = Symbol.for("mfr7000.tunnel.restarted");
const HOOKED = Symbol.for("mfr7000.tunnel.hooked");

const PROFILE_ZDO = 0x0000;
const PROFILE_HA = 0x0104;
const CLUSTER_TUNNEL = 0x0fa0;
const CMD_TIME = 0x24;
const APPLICATION_ENDPOINT = 1;

const EZSP_CONFIG_APPLICATION_ZDO_FLAGS = 0x2a;
const APP_HANDLES_UNSUPPORTED_ZDO_REQUESTS = 0x02;
const APS_OPTION_ZDO_RESPONSE_REQUIRED = 0x4000;
/** ENABLE_ROUTE_DISCOVERY | ENABLE_ADDRESS_DISCOVERY, the options zigbee-herdsman uses for answers */
const APS_OPTIONS = 0x0100 | 0x1000;
/** Asks the destination for an APS acknowledgement, used by zigbee-herdsman for requests */
const APS_OPTION_RETRY = 0x0040;
const OUTGOING_DIRECT = 0;
const INCOMING_UNICAST = 0;
const STATUS_OK = 0;
const ZDP_NOT_SUPPORTED = 0x84;

const DUPLICATE_WINDOW_MS = 5_000;
const QUEUE_LIMIT_MS = 5_000;
const DELIVERY_TIMEOUT_MS = 10_000;
const ADOPT_RETRY_MS = 60_000;
/** The clock of the lock lost more than 3 minutes in one hour, and it is the one that checks the temporary passwords */
const CLOCK_INTERVAL_MS = 600_000;

const MODEL_ID = "LC0001";
const MANUFACTURER_NAME = "REXENSE";

const REQUIRED = {
    adapter: ["registerFixedEndpoints", "emberSetEzspConfigValue", "checkInterpanLock", "emit"],
    ezsp: ["ezspIncomingMessageHandler", "ezspGetConfigurationValue", "ezspSendUnicast", "on", "removeListener"],
    queue: ["execute"],
};

const hex = (value) => `0x${value.toString(16).padStart(4, "0")}`;

/** Why this adapter cannot carry the tunnel, or undefined if it can. */
function unsupportedReason(adapter) {
    if (!adapter || adapter.constructor.name !== "EmberAdapter") {
        return `needs the 'ember' adapter, found '${adapter?.constructor.name}'`;
    }

    for (const [name, methods] of Object.entries(REQUIRED)) {
        const target = name === "adapter" ? adapter : adapter[name];
        const missing = methods.filter((method) => typeof target?.[method] !== "function");

        if (missing.length > 0) {
            return `this zigbee-herdsman version changed: ${name}.${missing.join(", ")} not found`;
        }
    }
}

/** From the next initialization on, ask the NCP for the ZDO requests its stack does not handle. */
function hookInitialization(adapterClass, logger) {
    const original = adapterClass.registerFixedEndpoints;

    if (original[HOOKED]) {
        return;
    }

    // Runs right after the other configuration values and before the network comes up
    async function registerFixedEndpoints() {
        try {
            const [status, flags] = await this.ezsp.ezspGetConfigurationValue(EZSP_CONFIG_APPLICATION_ZDO_FLAGS);
            const current = status === STATUS_OK ? flags : 0;
            await this.emberSetEzspConfigValue(EZSP_CONFIG_APPLICATION_ZDO_FLAGS, current | APP_HANDLES_UNSUPPORTED_ZDO_REQUESTS);
        } catch (error) {
            logger.error(`Could not set the ZDO flags of the adapter: ${error.message}`, NS);
        }

        return await original.call(this);
    }

    registerFixedEndpoints[HOOKED] = true;
    adapterClass.registerFixedEndpoints = registerFixedEndpoints;
}

async function zdoFlags(adapter) {
    const [status, flags] = await adapter.ezsp.ezspGetConfigurationValue(EZSP_CONFIG_APPLICATION_ZDO_FLAGS);
    return {flags, enabled: status === STATUS_OK && (flags & APP_HANDLES_UNSUPPORTED_ZDO_REQUESTS) !== 0};
}

function timePayload(now = new Date()) {
    const utc = Math.floor(now.getTime() / 1000);
    const payload = Buffer.alloc(8);
    payload.writeUInt32BE(utc, 0);
    payload.writeUInt32BE(utc - now.getTimezoneOffset() * 60, 4);
    return payload;
}

export default class Mfr7000Tunnel {
    #sequence = 0;
    #deliveries = new Map();
    #recent = new Map();
    #spoke = new Set();
    #adopting = new Map();
    #detach;

    constructor(
        zigbee,
        mqtt,
        _state,
        publishEntityState,
        eventBus,
        _enableDisableExtension,
        restartCallback,
        _addExtension,
        _settings,
        logger,
    ) {
        this.zigbee = zigbee;
        this.mqtt = mqtt;
        this.publishEntityState = publishEntityState;
        this.eventBus = eventBus;
        this.restartCallback = restartCallback;
        this.logger = logger;
    }

    async start() {
        const reason = await this.#turnOn(this.zigbee.zhController?.adapter);

        if (reason) {
            this.logger.error(`Lock tunnel disabled: ${reason}. The other devices are not affected.`, NS);
        }

        for (const device of this.zigbee.devicesIterator((zh) => zh.modelID === MODEL_ID)) {
            await this.publishEntityState(device, {tunnel: !reason});
        }
    }

    // biome-ignore lint/suspicious/useAwait: API
    async stop() {
        this.eventBus.removeListeners(this);
        this.#detach?.();
        this.#detach = undefined;

        for (const delivery of [...this.#deliveries.values()]) {
            delivery.reject(new Error("Zigbee2MQTT is stopping"));
        }
    }

    adjustMessageBeforePublish() {}

    /** Returns why the tunnel cannot be used, or undefined if it is ready. */
    async #turnOn(adapter) {
        const reason = unsupportedReason(adapter);

        if (reason) {
            return reason;
        }

        hookInitialization(Object.getPrototypeOf(adapter), this.logger);
        const {flags, enabled} = await zdoFlags(adapter);

        if (!enabled) {
            // Once per process, so that an adapter that refuses the flag never causes a restart loop
            if (globalThis[RESTARTED]) {
                return "the adapter refused the ZDO flags";
            }

            globalThis[RESTARTED] = true;
            await this.#restart();
        }

        this.#attach(adapter);
        this.logger.info(`Lock tunnel ready (ZDO flags=${flags})`, NS);
    }

    /**
     * Never resolves, which holds this start where it is: the extensions that would come next belong to the
     * next one. The Home Assistant extension, for one, starts a timer that crashes Zigbee2MQTT 2.14.4 if it is
     * stopped within 5 seconds.
     */
    async #restart() {
        this.logger.info("Starting Zigbee2MQTT again to turn on the lock tunnel in the adapter", NS);
        this.restartCallback();
        await new Promise(() => {});
    }

    #attach(adapter) {
        const {ezsp} = adapter;
        const original = ezsp.ezspIncomingMessageHandler;
        const incoming = (type, apsFrame, packetInfo, messageContents) => {
            if (apsFrame.profileId === PROFILE_ZDO) {
                if (apsFrame.clusterId === CLUSTER_TUNNEL) {
                    this.#onTunnel(packetInfo, Buffer.from(messageContents));
                    return;
                }

                if (apsFrame.options & APS_OPTION_ZDO_RESPONSE_REQUIRED) {
                    // Broadcasts are never refused
                    if (type === INCOMING_UNICAST) {
                        this.#refuseZdo(packetInfo.senderShortId, apsFrame.clusterId, messageContents[0] ?? 0);
                    }

                    return;
                }
            }

            original.call(ezsp, type, apsFrame, packetInfo, messageContents);
        };
        const messageSent = (status, _type, destination, apsFrame, messageTag) => {
            if (apsFrame.profileId === PROFILE_ZDO && apsFrame.clusterId === CLUSTER_TUNNEL) {
                const delivery = this.#deliveries.get(`${destination}:${messageTag}`);

                if (status === STATUS_OK) {
                    delivery?.resolve();
                } else {
                    delivery?.reject(new Error("the lock did not confirm the message (asleep or out of range)"));
                }
            }
        };

        this.adapter = adapter;
        ezsp.ezspIncomingMessageHandler = incoming;
        ezsp.on("messageSent", messageSent);
        this.eventBus.onDeviceInterview(this, (data) => {
            if (data.status === "failed" && this.#spoke.has(data.device.ieeeAddr)) {
                this.#adopt(data.device.zh);
            }
        });

        const api = {
            send: async (networkAddress, command, data) => await this.#send(networkAddress, command, data),
            syncTime: async (networkAddress) => await this.#send(networkAddress, CMD_TIME, timePayload()),
            publish: (ieeeAddr, topic, payload, retain) => this.#publish(ieeeAddr, topic, payload, retain),
        };
        globalThis[API] = api;

        const clock = setInterval(() => this.#setClocks(), CLOCK_INTERVAL_MS);
        this.#setClocks();

        this.#detach = () => {
            clearInterval(clock);

            if (ezsp.ezspIncomingMessageHandler === incoming) {
                delete ezsp.ezspIncomingMessageHandler;
            }

            ezsp.removeListener("messageSent", messageSent);

            if (globalThis[API] === api) {
                delete globalThis[API];
            }
        };
    }

    #setClocks() {
        for (const device of this.zigbee.devicesIterator((zh) => zh.modelID === MODEL_ID)) {
            this.#send(device.zh.networkAddress, CMD_TIME, timePayload()).catch((error) =>
                this.logger.debug(`Could not set the clock of ${device.ieeeAddr}: ${error.message}`, NS),
            );
        }
    }

    /** Outside `zigbee2mqtt/` and out of the log: names of people and temporary passwords go through here. */
    #publish(ieeeAddr, topic, payload, retain) {
        this.mqtt
            .publish(`${ieeeAddr}/${topic}`, JSON.stringify(payload), {
                baseTopic: NS,
                clientOptions: {qos: 1, retain},
                skipLog: true,
                skipReceive: false,
            })
            .catch((error) => this.logger.warning(`Could not publish the ${topic} of ${ieeeAddr}: ${error.message}`, NS));
    }

    #onTunnel(packetInfo, body) {
        const networkAddress = packetInfo.senderShortId;

        if (body.length < 4 || body.length !== 4 + body.readUInt16BE(2)) {
            this.logger.warning(`Malformed tunnel message from ${hex(networkAddress)} (${body.length} bytes)`, NS);
            return;
        }

        this.#acknowledge(networkAddress, body[0]);

        if (this.#isDuplicate(networkAddress, body)) {
            return;
        }

        if (body[1] === CMD_TIME && body.length === 4) {
            this.#send(networkAddress, CMD_TIME, timePayload()).catch((error) =>
                this.logger.warning(`Could not answer the time request of ${hex(networkAddress)}: ${error.message}`, NS),
            );
        }

        const device = this.zigbee.zhController.getDeviceByNetworkAddress(networkAddress);

        if (device) {
            this.#spoke.add(device.ieeeAddr);

            if (device.interviewState === "FAILED") {
                this.#adopt(device);
            }
        }

        // No ZCL header: the first byte is a sequence number and must not be read as a frame control.
        // Delivered as endpoint 1: zigbee-herdsman would create an endpoint 0 and the interview would wait
        // 10 seconds for each attribute of it.
        this.adapter.emit("zclPayload", {
            clusterID: CLUSTER_TUNNEL,
            header: undefined,
            address: networkAddress,
            data: body,
            endpoint: APPLICATION_ENDPOINT,
            linkquality: packetInfo.lastHopLqi,
            groupID: 0,
            wasBroadcast: false,
            destinationEndpoint: 0,
        });
    }

    #isDuplicate(networkAddress, body) {
        const now = Date.now();

        for (const [key, time] of this.#recent) {
            if (now - time >= DUPLICATE_WINDOW_MS) {
                this.#recent.delete(key);
            }
        }

        const key = `${networkAddress}:${body.toString("hex")}`;
        const duplicate = this.#recent.has(key);

        if (!duplicate) {
            this.#recent.set(key, now);
        }

        return duplicate;
    }

    /** The confirmation the Intelbras hub sends for each message: a ZCL default response, endpoint 1 -> 0. */
    #acknowledge(networkAddress, sequence) {
        const frame = Zcl.Frame.create(
            Zcl.FrameType.GLOBAL,
            Zcl.Direction.SERVER_TO_CLIENT,
            true,
            undefined,
            sequence,
            "defaultRsp",
            CLUSTER_TUNNEL,
            {cmdId: 0, statusCode: STATUS_OK},
            {},
        );

        this.#unicast(networkAddress, {
            profileId: PROFILE_HA,
            clusterId: CLUSTER_TUNNEL,
            sourceEndpoint: APPLICATION_ENDPOINT,
            messageTag: 0,
            options: APS_OPTIONS,
            data: frame.toBuffer(),
        }).catch((error) => this.logger.debug(`Confirmation to ${hex(networkAddress)} not sent: ${error.message}`, NS));
    }

    /** With the flag set the stack stops refusing the ZDO requests it does not know, and the host has to. */
    #refuseZdo(networkAddress, clusterId, sequence) {
        this.#unicast(networkAddress, {
            profileId: PROFILE_ZDO,
            clusterId: clusterId | 0x8000,
            sourceEndpoint: 0,
            messageTag: 0,
            options: APS_OPTIONS,
            data: Buffer.from([sequence, ZDP_NOT_SUPPORTED]),
        }).catch((error) => this.logger.debug(`Refusal to ${hex(networkAddress)} not sent: ${error.message}`, NS));
    }

    /** Resolves when the lock confirms the reception at the APS layer. Never retries by itself. */
    async #send(networkAddress, command, data) {
        this.#sequence = (this.#sequence % 255) + 1;
        const messageTag = this.#sequence;
        const body = Buffer.concat([Buffer.from([messageTag, command, data.length >> 8, data.length & 0xff]), data]);
        const key = `${networkAddress}:${messageTag}`;
        const delivered = new Promise((resolve, reject) => {
            this.#deliveries.set(key, {resolve, reject});
        });
        // Handled below; avoids an unhandled rejection if it fails while the message is still queued
        delivered.catch(() => {});
        let timer;

        try {
            await this.#unicast(networkAddress, {
                profileId: PROFILE_ZDO,
                clusterId: CLUSTER_TUNNEL,
                sourceEndpoint: 0,
                messageTag,
                options: APS_OPTIONS | APS_OPTION_RETRY,
                data: body,
            });
            timer = setTimeout(
                () => this.#deliveries.get(key)?.reject(new Error("no delivery report from the adapter")),
                DELIVERY_TIMEOUT_MS,
            );
            await delivered;
        } finally {
            clearTimeout(timer);
            this.#deliveries.delete(key);
        }
    }

    /**
     * Goes straight to the EZSP layer for two reasons: `sendZdo` writes the payload to the debug log, and it
     * can hold the remote key of the lock; and the queue slot of the device may be taken by the interview.
     */
    async #unicast(networkAddress, {profileId, clusterId, sourceEndpoint, messageTag, options, data}) {
        const {adapter} = this;
        const queuedAt = Date.now();

        await adapter.queue.execute(async () => {
            if (Date.now() - queuedAt > QUEUE_LIMIT_MS) {
                throw new Error("the message waited too long for the adapter and was dropped");
            }

            adapter.checkInterpanLock();

            const apsFrame = {
                profileId,
                clusterId,
                sourceEndpoint,
                destinationEndpoint: 0,
                options,
                groupId: 0,
                sequence: 0,
            };
            const [status] = await adapter.ezsp.ezspSendUnicast(OUTGOING_DIRECT, networkAddress, apsFrame, messageTag, data);

            if (status !== STATUS_OK) {
                throw new Error(`the adapter refused the message (status=${status})`);
            }
        }, `${NS}:${networkAddress}`);
    }

    /**
     * The hub never asked the lock for its node and simple descriptors, so it is not known whether it answers.
     * If the interview fails, what identifies the lock is the tunnel plus the model it reports.
     */
    async #adopt(device) {
        const now = Date.now();

        if (now - (this.#adopting.get(device.ieeeAddr) ?? 0) < ADOPT_RETRY_MS) {
            return;
        }

        this.#adopting.set(device.ieeeAddr, now);

        try {
            if (!device.modelID) {
                const endpoint = device.getEndpoint(APPLICATION_ENDPOINT) ?? device.createEndpoint(APPLICATION_ENDPOINT);
                await endpoint.read("genBasic", ["modelId", "manufacturerName", "powerSource"], {sendPolicy: "immediate"});
            }

            if (device.modelID !== MODEL_ID || device.manufacturerName !== MANUFACTURER_NAME) {
                this.logger.warning(`${device.ieeeAddr} uses the lock tunnel but is '${device.modelID}'/'${device.manufacturerName}'`, NS);
                return;
            }

            if (device.interviewState !== "FAILED") {
                return;
            }

            if (device.type === "Unknown") {
                device._type = "EndDevice";
            }

            device._interviewState = "SUCCESSFUL";
            device.save();

            const entity = this.zigbee.resolveEntity(device.ieeeAddr);
            await entity.resolveDefinition(true);
            this.logger.info(`Lock '${entity.name}' accepted without a complete interview`, NS);
            this.eventBus.emitDeviceInterview({status: "successful", device: entity});
        } catch (error) {
            this.logger.warning(`Could not identify the lock ${device.ieeeAddr}: ${error.message}`, NS);
        }
    }
}
