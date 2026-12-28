/**
 * Zigbee2MQTT external converter for the Intelbras MFR 7000 lock (Zigbee model LC0001 / REXENSE).
 *
 * Needs the external extension `mfr7000_tunnel.mjs`, which carries the messages. They use the data
 * points of the Tuya "Residential Lock DP Reference", as captured from an Intelbras
 * MCA 1002 hub:
 *
 *     message = sequence(1) command(1) length(2) data
 *     data    = records; in RECORD, preceded by 00 and the time of the lock (Unix, 4 bytes)
 *     record  = dp(1) type(1) length(2) value
 *
 * The key for remote unlocking (8 digits) is created here and written to the lock when it is paired. It is
 * stored in the Zigbee2MQTT database, like the network key, and never published or logged.
 *
 * The lock only knows numbers. The names of the people, who owns each credential, the temporary passwords in
 * use and the last accesses are kept in the same database and published, retained, on
 * `mfr7000/<ieee address>/registry`. The digits of a temporary password created here go out once, not
 * retained, on `mfr7000/<ieee address>/password`, and are not kept anywhere.
 */

import {randomInt} from "node:crypto";
import fz from "zigbee-herdsman-converters/converters/fromZigbee";
import exposes from "zigbee-herdsman-converters/lib/exposes";
import zhcLogger from "zigbee-herdsman-converters/lib/logger";
import reporting from "zigbee-herdsman-converters/lib/reporting";

const NS = "zhc:mfr7000";
const e = exposes.presets;
const ea = exposes.access;
const logger = {
    info: (message) => zhcLogger.logger.info(message, NS),
    warning: (message) => zhcLogger.logger.warning(message, NS),
};

const CLUSTER_TUNNEL = 0x0fa0;
const COMMAND = {SEND: 0x04, REPORT: 0x05, RECORD: 0x23, DYNAMIC_PASSWORD: 0xc1};
const TYPE = {RAW: 0, BOOL: 1, VALUE: 2, ENUM: 4};
const DP = {
    DOOR: 8,
    ALARM: 9,
    BATTERY: 10,
    SOUND_VOLUME: 19,
    REMOTE_RESULT: 22,
    CREATE_TEMPORARY: 24,
    DELETE_TEMPORARY: 25,
    CLOSED_STATE: 47,
    SET_REMOTE_KEY: 48,
    REMOTE_CONTROL: 49,
    ENROLL: 54,
    DELETE: 55,
    UNLOCKED: 57,
};
/** Lists of the credentials that exist in the lock */
const LISTS = {58: "fingerprint", 59: "pin", 60: "tag"};
const ACCESS = {1: "fingerprint", 2: "pin", 3: "temporary_pin", 4: "dynamic_pin", 5: "tag", 7: "manual", 41: "remote"};
const CLOCK_ERROR_S = 300;
const ALARMS = [
    "wrong_fingerprint",
    "wrong_pin",
    "wrong_tag",
    "wrong_face",
    "bolt_stuck",
    "too_hot",
    "door_left_open",
    "bolt_not_out",
    "tampered",
    "key_inside",
    "low_battery",
];
const KEY_STATUS = {1: "failed", 2: "key not found", 3: "no uses left", 4: "key expired", 5: "wrong key"};
/** Answers that mean the lock no longer has our key, so it has to be written again */
const KEY_LOST = [2, 4, 5];

const CREDENTIALS = {pin: 1, tag: 2, fingerprint: 3};
const CREDENTIAL_NAMES = {0: "member", 1: "pin", 2: "tag", 3: "fingerprint"};
const ANY_ID = 999;
const STAGE = {START: 0x00, PROGRESS: 0xfc, FAILED: 0xfd, CANCEL: 0xfe, DONE: 0xff};
const STAGE_STATUS = {
    [STAGE.START]: "enrolling",
    [STAGE.PROGRESS]: "enrolling",
    [STAGE.FAILED]: "failed",
    [STAGE.CANCEL]: "cancelled",
    [STAGE.DONE]: "success",
};
const ENROLL_ERRORS = {
    0: "timeout",
    1: "rejected",
    2: "duplicate",
    3: "capacity",
    4: "invalid_pin",
    5: "pin_length",
    6: "invalid_type",
    7: "busy",
    8: "busy",
};
const DELETE_ERRORS = {1: "not_found", 2: "protected"};
const DELETED = 0xff;

const TEMPORARY_OK = 1;
const TEMPORARY_ERRORS = {0: "rejected", 2: "duplicate", 3: "capacity"};
const TEMPORARY_NOT_FOUND = 2;
/** First number of each kind of temporary password, as in the Mibo app */
const FIRST_ID = {one_time: 0x0001, periodic: 0x2001};
const ONE_TIME_VALIDITY_S = 24 * 3_600;
const DYNAMIC_VALIDITY_S = 5 * 60;
const REPEAT = {NEVER: 0, WEEKLY: 2};
const EVERY_DAY = [0, 1, 2, 3, 4, 5, 6];
const ACCESSES_KEPT = 30;
const MEMBERS = 999;

const KEY_ID = 1;
const DAY_S = 86_400;
/** What the Mibo app uses. The key is renewed about once a month, when the lock is awake. */
const KEY_VALIDITY_S = 365 * DAY_S;
const KEY_RENEW_BELOW_S = 335 * DAY_S;
const RENEW_RETRY_S = 3_600;
const CLEAN_RETRY_S = 3_600;
const ANSWER_TIMEOUT_MS = 12_000;
const ENROLL_TIMEOUT_MS = 90_000;
const DELETE_TIMEOUT_MS = 15_000;

/** Commands waiting for the answer of the lock, by `ieeeAddr:dp` */
const waiting = new Map();
/** Enrollments and deletions in progress, by `ieeeAddr` */
const operations = new Map();
/** Last attempt to renew the remote key, by `ieeeAddr` */
const renewals = new Map();
/** Last attempt to delete an expired temporary password, by `ieeeAddr` */
const cleanings = new Map();
/** Last registry published, by `ieeeAddr` */
const published = new Map();

const nowSeconds = () => Math.floor(Date.now() / 1000);

function uint16(value) {
    const buffer = Buffer.alloc(2);
    buffer.writeUInt16BE(value);
    return buffer;
}

export function record(dp, type, value) {
    return Buffer.concat([Buffer.from([dp, type]), uint16(value.length), value]);
}

export function remoteControl(unlock, key) {
    const viaApp = 1;
    return Buffer.concat([Buffer.from([unlock ? 1 : 0]), uint16(KEY_ID), Buffer.from(key, "ascii"), uint16(viaApp)]);
}

export function remoteKey(key, start, end) {
    const value = Buffer.alloc(21);
    value.writeUInt8(1, 0);
    value.writeUInt16BE(KEY_ID, 1);
    value.writeUInt32BE(start, 3);
    value.writeUInt32BE(end, 7);
    value.writeUInt16BE(0xffff, 11); // no limit of uses
    value.write(key, 13, "ascii");
    return value;
}

export function enrollRequest(type, member, administrator, stage = STAGE.START) {
    return Buffer.concat([Buffer.from([CREDENTIALS[type], stage, administrator ? 1 : 0]), uint16(member), uint16(ANY_ID)]);
}

export function deleteRequest(type, member, administrator, id) {
    const wholeMember = type === "member";
    return Buffer.concat([
        Buffer.from([wholeMember ? 0 : CREDENTIALS[type], STAGE.START, administrator ? 1 : 0]),
        uint16(member),
        uint16(wholeMember ? ANY_ID : id),
        Buffer.from([wholeMember ? 0 : 1]),
    ]);
}

const digits = (text, size) => typeof text === "string" && text.length === size && /^\d+$/.test(text);

/** `days`: 0 is Monday. The bit of each day comes from the Tuya reference; the captures had Monday to Wednesday together. */
export function temporaryPassword({id, start, end, days, from, to, password}) {
    const weekly = days !== undefined;
    const schedule = weekly ? [REPEAT.WEEKLY, days.reduce((bits, day) => bits | (1 << day), 0), ...from, ...to, 0] : [REPEAT.NEVER, 0, 0, 0, 0, 0, 1];
    const value = Buffer.alloc(27);
    value.writeUInt16BE(id, 0);
    value.writeUInt8(1, 3);
    value.writeUInt32BE(start, 6);
    value.writeUInt32BE(end, 10);
    Buffer.from(schedule).copy(value, 14);
    value.write(password, 21, "ascii");
    return value;
}

export function deleteTemporaryPassword(id) {
    return Buffer.concat([uint16(id), Buffer.from([0, 1, 0, 1])]);
}

export function dynamicPassword(expires, password) {
    const value = Buffer.alloc(12);
    value.writeUInt32BE(expires, 0);
    value.write(password, 4, "ascii");
    return value;
}

/** Pairs of bytes: position of a group of 8 numbers, and a bit for each number in use. */
export function parseList(value) {
    const ids = [];

    for (let at = 0; at + 1 < value.length; at += 2) {
        ids.push(...EVERY_DAY.concat(7).filter((bit) => value[at + 1] & (1 << bit)).map((bit) => value[at] * 8 + bit));
    }

    return ids;
}

/** Splits a tunnel message, or returns undefined if it is malformed. */
export function parse(body) {
    if (body.length < 4 || body.length !== 4 + body.readUInt16BE(2)) {
        return undefined;
    }

    const message = {command: body[1], timestamp: undefined, records: [], data: body.subarray(4)};
    let offset = 4;

    if (message.command === COMMAND.RECORD) {
        if (body.length < 9) {
            return undefined;
        }

        message.timestamp = body.readUInt32BE(5);
        offset = 9;
    } else if (message.command !== COMMAND.REPORT) {
        return message;
    }

    while (offset < body.length) {
        const end = offset + 4 <= body.length ? offset + 4 + body.readUInt16BE(offset + 2) : Number.POSITIVE_INFINITY;

        if (end > body.length) {
            return undefined;
        }

        message.records.push({dp: body[offset], type: body[offset + 1], value: body.subarray(offset + 4, end)});
        offset = end;
    }

    return message;
}

function tunnel() {
    const api = globalThis[Symbol.for("mfr7000.tunnel")];

    if (!api) {
        throw new Error("the external extension 'mfr7000_tunnel' is not running, see the Zigbee2MQTT log");
    }

    return api;
}

const tunnelReady = () => globalThis[Symbol.for("mfr7000.tunnel")] !== undefined;

function memory(device) {
    device.meta.mfr7000 ??= {};
    const stored = device.meta.mfr7000;
    stored.credentials ??= {};
    stored.people ??= {};
    stored.temporary ??= {};
    stored.accesses ??= [];
    return stored;
}

/** A one-time password no longer opens the door after its use, so it leaves the list right away. */
const spent = ({type, used}) => type === "one_time" && used !== undefined;

const personName = (device, member) => memory(device).people[member]?.name ?? null;

/** Saves, and publishes for Home Assistant, what is kept here about the lock. */
function publishRegistry(device) {
    const {people, credentials, temporary, accesses} = memory(device);
    const registry = {
        people: Object.entries(people).map(([id, person]) => ({id: Number(id), ...person})),
        credentials: Object.entries(credentials).map(([key, {member, administrator, name}]) => {
            const [type, id] = key.split(":");
            return {type, id: Number(id), member, administrator, name: name ?? null, person: personName(device, member)};
        }),
        temporary: Object.entries(temporary)
            .filter(([, password]) => !spent(password))
            .map(([id, password]) => ({id: Number(id), ...password})),
        accesses,
    };
    const text = JSON.stringify(registry);

    if (published.get(device.ieeeAddr) !== text && tunnelReady()) {
        published.set(device.ieeeAddr, text);
        tunnel().publish(device.ieeeAddr, "registry", registry, true);
    }
}

function saveRegistry(device) {
    device.save();
    publishRegistry(device);
}

/** Sends a command and waits for the answer of the lock, which `convert` delivers. It is never repeated by itself. */
async function ask(device, name, send) {
    const id = `${device.ieeeAddr}:${name}`;

    if (waiting.has(id)) {
        throw new Error("the lock has not answered the previous command yet");
    }

    let timer;
    const answer = new Promise((resolve, reject) => {
        waiting.set(id, {resolve, reject});
        timer = setTimeout(() => reject(new Error("the lock received the command but did not answer")), ANSWER_TIMEOUT_MS);
    });
    // Handled below; avoids an unhandled rejection if it fails while the message is still being sent
    answer.catch(() => {});

    try {
        await send();
        return await answer;
    } finally {
        clearTimeout(timer);
        waiting.delete(id);
    }
}

async function askRecord(device, dp, value) {
    return await ask(device, dp, () => tunnel().send(device.networkAddress, COMMAND.SEND, record(dp, TYPE.RAW, value)));
}

/** Key commands: 48 and 49. */
async function keyCommand(device, dp, value) {
    const [status] = await askRecord(device, dp, value);

    if (status !== 0) {
        if (KEY_LOST.includes(status)) {
            delete memory(device).keyExpires;
            device.save();
        }

        throw new Error(`the lock refused the command: ${KEY_STATUS[status] ?? `status ${status}`}`);
    }
}

/** Writes our remote key to the lock, creating it the first time. */
async function registerKey(device) {
    const stored = memory(device);

    if (!stored.key) {
        stored.key = randomInt(100_000_000).toString().padStart(8, "0");
        device.save();
    }

    const start = nowSeconds();
    const end = start + KEY_VALIDITY_S;
    await keyCommand(device, DP.SET_REMOTE_KEY, remoteKey(stored.key, start, end));
    stored.keyExpires = end;
    device.save();
}

function renewKeyIfNeeded(device) {
    const {keyExpires} = memory(device);
    const now = nowSeconds();

    if (!keyExpires || keyExpires - now >= KEY_RENEW_BELOW_S || now - (renewals.get(device.ieeeAddr) ?? 0) < RENEW_RETRY_S) {
        return;
    }

    renewals.set(device.ieeeAddr, now);
    registerKey(device)
        .then(() => logger.info(`Remote key of ${device.ieeeAddr} renewed`))
        .catch((error) => logger.warning(`Could not renew the remote key of ${device.ieeeAddr}: ${error.message}`));
}

/** Removes from the lock one temporary password that is no longer valid or was already used, to free its place there. */
function cleanTemporary(device) {
    const {temporary} = memory(device);
    const now = nowSeconds();
    const [id] = Object.entries(temporary).find(([, password]) => password.end < now || spent(password)) ?? [];

    if (id === undefined || operations.has(device.ieeeAddr) || now - (cleanings.get(device.ieeeAddr) ?? 0) < CLEAN_RETRY_S) {
        return;
    }

    cleanings.set(device.ieeeAddr, now);
    askRecord(device, DP.DELETE_TEMPORARY, deleteTemporaryPassword(Number(id)))
        .then((answer) => {
            if ([TEMPORARY_OK, TEMPORARY_NOT_FOUND].includes(answer[6])) {
                delete temporary[id];
                cleanings.delete(device.ieeeAddr);
                saveRegistry(device);
            } else {
                logger.info(`Finished password ${id} of ${device.ieeeAddr} not deleted: the lock answered ${answer[6]}`);
            }
        })
        .catch((error) => logger.info(`Finished password ${id} of ${device.ieeeAddr} not deleted yet: ${error.message}`));
}

function finishOperation(ieeeAddr) {
    const operation = operations.get(ieeeAddr);
    clearTimeout(operation?.timer);
    operations.delete(ieeeAddr);
    return operation;
}

function remember(device, access) {
    const {accesses} = memory(device);
    accesses.unshift(access);
    accesses.splice(ACCESSES_KEPT);
}

/** The clock of the lock is not precise. Its time only matters for what it kept while out of range. */
function when(timestamp) {
    const now = nowSeconds();
    const late = now - (timestamp ?? now);

    if (Math.abs(late) > 30) {
        logger.info(`Event of the lock dated ${late} s ago`);
    }

    return new Date((Math.abs(late) > CLOCK_ERROR_S ? timestamp : now) * 1000).toISOString();
}

function accessPayload(device, method, id, timestamp) {
    const {credentials, temporary} = memory(device);
    const credential = `${method}:${id}`;
    const time = when(timestamp);

    if (Object.hasOwn(CREDENTIALS, method)) {
        credentials[credential] ??= {member: null, administrator: false};
    }

    const member = credentials[credential]?.member ?? null;
    let user = personName(device, member);

    if (method === "temporary_pin" && temporary[id]) {
        temporary[id].used = time;
        user = temporary[id].name;
    }

    remember(device, {time, method, id, user});

    return {
        action: `access_${method}`,
        action_id: id,
        action_member: member,
        action_user: user,
        action_time: time,
        last_access_method: method,
        last_access_id: id,
        last_access_member: member,
        last_access_user: user,
        last_access_time: time,
    };
}

function credentialPayload(device, dp, value) {
    if (value.length < 9 || CREDENTIAL_NAMES[value[0]] === undefined) {
        return {};
    }

    const [kind, stage, administrator] = value;
    const type = CREDENTIAL_NAMES[kind];
    const member = value.readUInt16BE(3);
    const id = value.readUInt16BE(5);
    const code = value[8];
    const enrolling = dp === DP.ENROLL;
    const {credentials, people} = memory(device);
    const owned = Object.keys(credentials).filter((key) => credentials[key].member === member);
    // Someone without credentials is only known here: the lock answers "not_found", which is still reported
    const deleted = code === DELETED || (type === "member" && owned.length === 0 && DELETE_ERRORS[code] === "not_found");
    const status = enrolling ? (STAGE_STATUS[stage] ?? "unknown") : deleted ? "success" : "failed";
    const pending = operations.get(device.ieeeAddr);
    const operation = pending?.dp === dp && pending.type === type && pending.member === member ? pending : undefined;

    if (status === "success") {
        if (enrolling) {
            credentials[`${type}:${id}`] = {member, administrator: administrator === 1, name: operation?.name};
        } else if (type === "member") {
            for (const key of owned) {
                delete credentials[key];
            }

            delete people[member];
        } else {
            delete credentials[`${type}:${id}`];
        }

        saveRegistry(device);
    }

    if (operation && ["success", "failed", "cancelled"].includes(status)) {
        finishOperation(device.ieeeAddr);
    }

    const failed = status === "failed" || (!enrolling && code !== DELETED);
    const payload = {
        credential_operation: enrolling ? "enroll" : "delete",
        credential_status: status,
        credential_error: failed ? ((enrolling ? ENROLL_ERRORS : DELETE_ERRORS)[code] ?? "rejected") : "none",
        credential_type: type,
        credential_member: member,
        credential_id: id === ANY_ID ? null : id,
    };

    if (enrolling && stage === STAGE.START) {
        payload.credential_progress = 0;
        payload.credential_total = value[7];
    } else if (enrolling && (stage === STAGE.PROGRESS || stage === STAGE.DONE)) {
        payload.credential_progress = value[7];
    }

    return payload;
}

function answered(device, name, value) {
    waiting.get(`${device.ieeeAddr}:${name}`)?.resolve(value);
}

const fzTunnel = {
    cluster: CLUSTER_TUNNEL,
    type: ["raw"],
    convert: (_model, msg) => {
        const {device} = msg;
        const message = parse(Buffer.from(msg.data));

        if (!message) {
            logger.warning(`Malformed message from ${device.ieeeAddr} ignored`);
            return;
        }

        const payload = {tunnel: tunnelReady()};

        if (message.command === COMMAND.DYNAMIC_PASSWORD && message.data.length === 1) {
            answered(device, "dynamic", message.data);
        }

        for (const {dp, type, value} of message.records) {
            const isNumber = [TYPE.BOOL, TYPE.VALUE, TYPE.ENUM].includes(type) && value.length >= 1 && value.length <= 4;
            const number = isNumber ? value.readUIntBE(0, value.length) : undefined;

            if (ACCESS[dp] && isNumber) {
                Object.assign(payload, accessPayload(device, ACCESS[dp], number, message.timestamp));
                device.save();
            } else if (dp === DP.UNLOCKED && isNumber) {
                payload.state = number ? "UNLOCK" : "LOCK";
            } else if (dp === DP.DOOR && isNumber) {
                payload.contact = number === 0;
            } else if (dp === DP.BATTERY && isNumber) {
                // It swings when the motor runs, so it only counts until the standard report arrives
                if (!memory(device).zclBattery) {
                    payload.battery = number;
                }
            } else if (dp === DP.SOUND_VOLUME && isNumber) {
                payload.sound_volume = number;
            } else if (dp === DP.ALARM && isNumber) {
                const alarm = ALARMS[number] ?? "unknown";
                const time = when(message.timestamp);
                Object.assign(payload, {action: `alarm_${alarm}`, action_time: time, last_alarm: alarm, last_alarm_time: time});
                remember(device, {time, alarm});
                device.save();
            } else if (
                ((dp === DP.SET_REMOTE_KEY || dp === DP.REMOTE_CONTROL) && value.length === 3) ||
                ((dp === DP.CREATE_TEMPORARY || dp === DP.DELETE_TEMPORARY) && value.length === 7)
            ) {
                answered(device, dp, value);
            } else if (LISTS[dp]) {
                for (const id of parseList(value)) {
                    memory(device).credentials[`${LISTS[dp]}:${id}`] ??= {member: null, administrator: false};
                }

                device.save();
                answered(device, dp, value);
            } else if (dp === DP.ENROLL || dp === DP.DELETE) {
                Object.assign(payload, credentialPayload(device, dp, value));
            } else if (dp !== DP.REMOTE_RESULT && dp !== DP.CLOSED_STATE) {
                logger.info(`Unknown data point ${dp} from ${device.ieeeAddr} (type ${type}, ${value.length} bytes)`);
            }
        }

        publishRegistry(device);
        renewKeyIfNeeded(device);
        cleanTemporary(device);
        return payload;
    },
};

const fzBattery = {
    ...fz.battery,
    convert: (model, msg, publish, options, meta) => {
        const payload = fz.battery.convert(model, msg, publish, options, meta);

        if (payload?.battery !== undefined && !memory(msg.device).zclBattery) {
            memory(msg.device).zclBattery = true;
            msg.device.save();
        }

        return {...payload, tunnel: tunnelReady()};
    },
};

const fzDiagnostic = {
    cluster: "haDiagnostic",
    type: ["attributeReport", "readResponse"],
    convert: (_model, msg) => {
        const payload = {tunnel: tunnelReady()};

        if (msg.data.lastMessageRssi !== undefined) {
            payload.lock_rssi = msg.data.lastMessageRssi;
        }

        return payload;
    },
};

const tzState = {
    key: ["state"],
    convertSet: async (_entity, _key, value, meta) => {
        const target = String(value).toUpperCase();

        // Anything else must fail instead of falling back to one of the two
        if (target !== "LOCK" && target !== "UNLOCK") {
            throw new Error(`invalid value '${value}', use LOCK or UNLOCK`);
        }

        const {device} = meta;

        if (!memory(device).keyExpires) {
            await registerKey(device);
        }

        await keyCommand(device, DP.REMOTE_CONTROL, remoteControl(target === "UNLOCK", memory(device).key));
        // The new state is published when the lock reports it
    },
};

function integerBetween(value, name, minimum, maximum) {
    if (!Number.isInteger(value) || value < minimum || value > maximum) {
        throw new Error(`${name} must be an integer from ${minimum} to ${maximum}`);
    }

    return value;
}

function optionalName(value) {
    const name = value.name ?? undefined;

    if (name !== undefined && (typeof name !== "string" || name.trim() === "" || name.length > 40)) {
        throw new Error("name must be a text with up to 40 characters");
    }

    return name?.trim();
}

function optionalAdministrator(value) {
    if (value.administrator !== undefined && typeof value.administrator !== "boolean") {
        throw new Error("administrator must be true or false");
    }

    return value.administrator;
}

function credentialKey(value) {
    if (!Object.hasOwn(CREDENTIALS, value.type)) {
        throw new Error(`type must be one of ${Object.keys(CREDENTIALS).join(", ")}`);
    }

    return `${value.type}:${integerBetween(value.credential_id, "credential_id", 0, 998)}`;
}

function credentialRequest(device, key, value) {
    const {credentials, people} = memory(device);

    if (key === "credential_delete") {
        const known = credentials[credentialKey(value)];
        const member = integerBetween(value.member_id ?? known?.member, "member_id", 1, MEMBERS);
        const administrator = optionalAdministrator(value) ?? known?.administrator ?? false;
        return {dp: DP.DELETE, type: value.type, member, id: value.credential_id, administrator};
    }

    const member = integerBetween(value.member_id, "member_id", 1, MEMBERS);
    const administrator = optionalAdministrator(value) ?? people[member]?.administrator ?? false;

    if (key === "member_delete") {
        return {dp: DP.DELETE, type: "member", member, administrator};
    }

    if (!Object.hasOwn(CREDENTIALS, value.type)) {
        throw new Error(`type must be one of ${Object.keys(CREDENTIALS).join(", ")}`);
    }

    return {dp: DP.ENROLL, type: value.type, member, administrator, name: optionalName(value)};
}

const OPERATIONS = {
    credential_enroll: "enroll",
    credential_delete: "delete",
    member_delete: "delete",
    credential_sync: "sync",
    temporary_password_create: "create",
    temporary_password_delete: "delete",
};

function beginOperation(device, key, operation, publish) {
    if (operations.has(device.ieeeAddr)) {
        throw new Error("wait for the current operation with the credentials to finish");
    }

    operations.set(device.ieeeAddr, operation);
    publish({
        credential_operation: OPERATIONS[key],
        credential_status: "starting",
        credential_error: "none",
        credential_type: operation.type,
        credential_member: operation.member ?? null,
        credential_id: operation.id ?? null,
        credential_progress: 0,
        credential_total: 0,
    });
}

const tzCredentials = {
    key: ["credential_enroll", "credential_delete", "member_delete", "credential_cancel"],
    convertSet: async (_entity, key, value, meta) => {
        const {device} = meta;

        if (key === "credential_cancel") {
            const current = operations.get(device.ieeeAddr);

            if (current?.dp !== DP.ENROLL) {
                throw new Error("there is no enrollment in progress");
            }

            const request = enrollRequest(current.type, current.member, current.administrator, STAGE.CANCEL);
            await tunnel().send(device.networkAddress, COMMAND.SEND, record(DP.ENROLL, TYPE.RAW, request));
            return;
        }

        const operation = credentialRequest(device, key, objectOf(key, value));
        const enrolling = operation.dp === DP.ENROLL;
        const {type, member, administrator, id} = operation;
        beginOperation(device, key, operation, meta.publish);
        operation.timer = setTimeout(
            () => {
                if (operations.get(device.ieeeAddr) === operation) {
                    finishOperation(device.ieeeAddr);
                    meta.publish({credential_status: "timeout", credential_error: "timeout"});
                }
            },
            enrolling ? ENROLL_TIMEOUT_MS : DELETE_TIMEOUT_MS,
        );

        try {
            const request = enrolling ? enrollRequest(type, member, administrator) : deleteRequest(type, member, administrator, id);
            await tunnel().send(device.networkAddress, COMMAND.SEND, record(operation.dp, TYPE.RAW, request));
        } catch (error) {
            if (operations.get(device.ieeeAddr) === operation) {
                finishOperation(device.ieeeAddr);
                meta.publish({credential_status: "failed", credential_error: "delivery"});
            }

            throw error;
        }
    },
};

/** Names and owners, which only exist here: nothing is sent to the lock. */
const tzRegistry = {
    key: ["person_save", "credential_save", "credential_forget"],
    convertSet: (_entity, key, value, meta) => {
        const {people, credentials} = memory(meta.device);
        const wanted = objectOf(key, value);
        const name = optionalName(wanted);

        if (key === "credential_forget") {
            // For a credential deleted at the lock itself. If it still opens the door, it comes back by itself.
            delete credentials[credentialKey(wanted)];
        } else if (key === "credential_save") {
            const credential = credentialKey(wanted);
            const known = credentials[credential];
            const member = wanted.member_id === undefined ? (known?.member ?? null) : integerBetween(wanted.member_id, "member_id", 1, MEMBERS);
            const administrator = optionalAdministrator(wanted) ?? known?.administrator ?? people[member]?.administrator ?? false;
            credentials[credential] = {member, administrator, name: name ?? known?.name};
        } else {
            // The numbers of the owners of known credentials are taken even without a name
            const taken = [...Object.keys(people), ...Object.values(credentials).map(({member}) => member ?? 0)].map(Number);
            const member = integerBetween(wanted.member_id ?? Math.max(0, ...taken) + 1, "member_id", 1, MEMBERS);

            if (name === undefined) {
                throw new Error("name must be a text with up to 40 characters");
            }

            people[member] = {name, administrator: optionalAdministrator(wanted) ?? people[member]?.administrator ?? false};
        }

        saveRegistry(meta.device);
    },
};

function objectOf(key, value) {
    if (typeof value !== "object" || value === null || Array.isArray(value)) {
        throw new Error(`${key} needs an object`);
    }

    return value;
}

/** "07:30" -> [7, 30] */
function hourAndMinute(text, name) {
    const match = /^([01]\d|2[0-3]):([0-5]\d)(:00)?$/.exec(text);

    if (!match) {
        throw new Error(`${name} must be a time like 07:30`);
    }

    return [Number(match[1]), Number(match[2])];
}

const randomDigits = (size) => randomInt(10 ** (size - 1), 10 ** size).toString();

/** What the lock needs to know, and what is kept about the password: everything but its digits. */
function temporaryRequest(device, value) {
    const {temporary} = memory(device);
    const now = nowSeconds();
    const name = optionalName(value) ?? null;

    if (value.type === "dynamic") {
        return {type: value.type, name, end: now + DYNAMIC_VALIDITY_S, password: randomDigits(8)};
    }

    if (!Object.hasOwn(FIRST_ID, value.type)) {
        throw new Error("type must be one of one_time, periodic, dynamic");
    }

    let id = FIRST_ID[value.type];

    while (temporary[id]) {
        id += 1;
    }

    if (value.type === "one_time") {
        return {type: value.type, name, id, start: now, end: now + ONE_TIME_VALIDITY_S, password: randomDigits(6)};
    }

    if (value.password !== undefined && !digits(value.password, 6)) {
        throw new Error("password must have 6 digits");
    }

    const start = integerBetween(value.start ?? now, "start", 0, 0xffffffff);
    const end = integerBetween(value.end, "end", 0, 0xffffffff);
    const days = value.days ?? EVERY_DAY;
    const from = hourAndMinute(value.from ?? "00:00", "from");
    const to = hourAndMinute(value.to ?? "23:59", "to");

    if (end <= start || end <= now) {
        throw new Error("end must be after start and in the future");
    }

    if (!Array.isArray(days) || days.length === 0 || days.some((day) => !EVERY_DAY.includes(day))) {
        throw new Error("days must be a list of numbers from 0 (Monday) to 6 (Sunday)");
    }

    if (to[0] * 60 + to[1] <= from[0] * 60 + from[1]) {
        throw new Error("to must be after from");
    }

    return {type: value.type, name, id, start, end, days: [...new Set(days)].sort(), from, to, password: value.password ?? randomDigits(6)};
}

const clock = (time) => time?.map((part) => String(part).padStart(2, "0")).join(":");

async function createTemporary(device, request) {
    const {id, type, name, start, end, days, from, to, password} = request;

    if (type === "dynamic") {
        const send = () => tunnel().send(device.networkAddress, COMMAND.DYNAMIC_PASSWORD, dynamicPassword(end, password));
        const [status] = await ask(device, "dynamic", send);
        return status === 0 ? "none" : "rejected";
    }

    const answer = await askRecord(device, DP.CREATE_TEMPORARY, temporaryPassword(request));

    if (answer.readUInt16BE(0) !== id || answer[6] !== TEMPORARY_OK) {
        return TEMPORARY_ERRORS[answer[6]] ?? "rejected";
    }

    memory(device).temporary[id] = {type, name, start, end, days, from: clock(from), to: clock(to)};
    saveRegistry(device);
    return "none";
}

async function deleteTemporary(device, id) {
    const answer = await askRecord(device, DP.DELETE_TEMPORARY, deleteTemporaryPassword(id));

    if (![TEMPORARY_OK, TEMPORARY_NOT_FOUND].includes(answer[6])) {
        return "rejected";
    }

    delete memory(device).temporary[id];
    saveRegistry(device);
    return "none";
}

async function askLists(device) {
    for (const dp of Object.keys(LISTS)) {
        await askRecord(device, Number(dp), Buffer.from([1]));
    }

    publishRegistry(device);
    return "none";
}

const tzTemporary = {
    key: ["temporary_password_create", "temporary_password_delete", "credential_sync"],
    convertSet: async (_entity, key, value, meta) => {
        const {device} = meta;
        let request = {type: "all"};
        let run = () => askLists(device);

        if (key === "temporary_password_create") {
            request = temporaryRequest(device, objectOf(key, value));
            run = () => createTemporary(device, request);
        } else if (key === "temporary_password_delete") {
            const id = integerBetween(objectOf(key, value).id, "id", 1, 0xffff);
            request = {type: memory(device).temporary[id]?.type ?? "one_time", id};
            run = () => deleteTemporary(device, id);
        }

        const operation = {type: request.type, id: request.id};
        beginOperation(device, key, operation, meta.publish);
        let error;

        try {
            error = await run();
        } catch (failure) {
            meta.publish({credential_status: "failed", credential_error: "delivery"});
            throw failure;
        } finally {
            if (operations.get(device.ieeeAddr) === operation) {
                finishOperation(device.ieeeAddr);
            }
        }

        meta.publish({credential_status: error === "none" ? "success" : "failed", credential_error: error});

        if (request.password !== undefined && error === "none") {
            const {type, name, end, password} = request;
            tunnel().publish(device.ieeeAddr, "password", {password, type, name, end}, false);
            // The hub sends the time after each one, and the lock is the one that checks the validity
            await tunnel().syncTime(device.networkAddress);
        }
    },
};

async function configure(device) {
    await tunnel().syncTime(device.networkAddress);
    await registerKey(device);

    // Useful but not essential: the lock works without them
    const endpoint = device.getEndpoint(1);
    const optional = {
        "battery report": () => reporting.batteryPercentageRemaining(endpoint),
        "signal report": () =>
            endpoint.configureReporting("haDiagnostic", [
                {attribute: "lastMessageRssi", minimumReportInterval: 600, maximumReportInterval: 3600, reportableChange: 5},
            ]),
    };

    for (const [name, action] of Object.entries(optional)) {
        try {
            await action();
        } catch (error) {
            logger.info(`${name} of ${device.ieeeAddr} not configured: ${error.message}`);
        }
    }
}

const credentialForm = (name, description) => exposes.composite(name, name, ea.SET).withDescription(description);
const memberFeatures = () => [
    exposes.numeric("member_id", ea.SET).withValueMin(1).withValueMax(999).withDescription("Number of the person in the lock"),
    exposes.binary("administrator", ea.SET, true, false).withDescription("Role the person has in the lock"),
];
const typeFeature = () => exposes.enum("type", ea.SET, Object.keys(CREDENTIALS));
const withFeatures = (form, features) => features.reduce((result, feature) => result.withFeature(feature), form);

export default {
    fingerprint: [{modelID: "LC0001", manufacturerName: "REXENSE"}],
    model: "MFR 7000",
    vendor: "Intelbras",
    description: "Smart door lock",
    fromZigbee: [fzTunnel, fzBattery, fzDiagnostic],
    toZigbee: [tzState, tzCredentials, tzRegistry, tzTemporary],
    configure,
    onEvent: (event) => {
        if (event.type === "stop") {
            const {ieeeAddr} = event.data;
            finishOperation(ieeeAddr);

            published.delete(ieeeAddr);

            for (const [id, {reject}] of waiting) {
                if (id.startsWith(`${ieeeAddr}:`)) {
                    reject(new Error("the lock is no longer available"));
                }
            }
        }
    },
    exposes: [
        exposes.lock().withState("state", "LOCK", "UNLOCK", "State of the lock", ea.STATE_SET),
        e.contact(),
        e.battery(),
        e.action([...Object.values(ACCESS).map((method) => `access_${method}`), ...[...ALARMS, "unknown"].map((alarm) => `alarm_${alarm}`)]),
        exposes.enum("last_access_method", ea.STATE, Object.values(ACCESS)).withDescription("How the lock was last opened"),
        exposes.numeric("last_access_id", ea.STATE).withDescription("Credential used, as numbered by the lock"),
        exposes.numeric("last_access_member", ea.STATE).withDescription("Person who owns the credential, if enrolled through Zigbee2MQTT"),
        exposes.text("last_access_user", ea.STATE).withDescription("Name of the person, or of the temporary password"),
        exposes.text("last_access_time", ea.STATE).withDescription("When it happened"),
        exposes.enum("last_alarm", ea.STATE, [...ALARMS, "unknown"]).withDescription("Last alarm of the lock"),
        exposes.text("last_alarm_time", ea.STATE).withDescription("When it happened"),
        exposes.numeric("sound_volume", ea.STATE).withDescription("Volume set on the lock").withCategory("diagnostic"),
        exposes
            .numeric("lock_rssi", ea.STATE)
            .withUnit("dBm")
            .withDescription("Signal of the coordinator, as received by the lock")
            .withCategory("diagnostic"),
        exposes
            .binary("tunnel", ea.STATE, true, false)
            .withDescription("Whether remote commands can reach the lock (extension 'mfr7000_tunnel' running)")
            .withCategory("diagnostic"),
        withFeatures(credentialForm("credential_enroll", "Start an enrollment and finish it on the lock. The PIN is never sent."), [
            typeFeature(),
            ...memberFeatures(),
        ]),
        withFeatures(credentialForm("credential_delete", "Delete one credential."), [
            typeFeature(),
            ...memberFeatures(),
            exposes.numeric("credential_id", ea.SET).withValueMin(1).withValueMax(998),
        ]),
        withFeatures(credentialForm("member_delete", "Delete a person and all of their credentials."), memberFeatures()),
        exposes.enum("credential_cancel", ea.SET, ["CANCEL"]).withDescription("Cancel the enrollment in progress."),
        exposes.enum("credential_operation", ea.STATE, [...new Set(Object.values(OPERATIONS))]).withCategory("diagnostic"),
        exposes
            .enum("credential_status", ea.STATE, ["starting", "enrolling", "success", "failed", "cancelled", "timeout", "unknown"])
            .withCategory("diagnostic"),
        exposes
            .enum("credential_error", ea.STATE, [
                "none",
                "delivery",
                "protected",
                "not_found",
                ...new Set(Object.values(ENROLL_ERRORS)),
            ])
            .withCategory("diagnostic"),
        exposes
            .enum("credential_type", ea.STATE, [...Object.values(CREDENTIAL_NAMES), "one_time", "periodic", "dynamic", "all"])
            .withCategory("diagnostic"),
        exposes.numeric("credential_member", ea.STATE).withCategory("diagnostic"),
        exposes.numeric("credential_id", ea.STATE).withDescription("Number the lock gave to the credential").withCategory("diagnostic"),
        exposes.numeric("credential_progress", ea.STATE).withCategory("diagnostic"),
        exposes.numeric("credential_total", ea.STATE).withCategory("diagnostic"),
    ],
};
