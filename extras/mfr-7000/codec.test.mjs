/** Mensagens no formato das capturadas em um hub MCA 1002, com chave remota 12345678. */

import assert from "node:assert/strict";
import {test} from "node:test";
import {
    deleteRequest,
    deleteTemporaryPassword,
    dynamicPassword,
    enrollRequest,
    parse,
    parseList,
    record,
    remoteControl,
    remoteKey,
    temporaryPassword,
} from "./mfr7000.mjs";

const RAW = 0;
const hex = (text) => Buffer.from(text.replaceAll(" ", ""), "hex");
const KEY = "12345678";
const KEY_HEX = Buffer.from(KEY).toString("hex");

test("destrancar no formato capturado", () => {
    assert.deepEqual(record(49, RAW, remoteControl(true, KEY)), hex(`31 00 000d 01 0001 ${KEY_HEX} 0001`));
    assert.equal(remoteControl(false, KEY)[0], 0);
});

test("gravar a chave no formato capturado", () => {
    assert.deepEqual(
        record(48, RAW, remoteKey(KEY, 0x6b3bb3f0, 0x6d1ce770)),
        hex(`30 00 0015 01 0001 6b3bb3f0 6d1ce770 ffff ${KEY_HEX}`),
    );
    assert.equal(0x6d1ce770 - 0x6b3bb3f0, 365 * 86_400);
});

test("cadastrar senha no formato capturado", () => {
    assert.deepEqual(record(54, RAW, enrollRequest("pin", 3, true)), hex("36 00 0007 01 00 01 0003 03e7"));
});

test("apagar digital no formato capturado", () => {
    assert.deepEqual(record(55, RAW, deleteRequest("fingerprint", 3, true, 5)), hex("37 00 0008 03 00 01 0003 0005 01"));
});

test("resposta do destrancar", () => {
    const {command, records} = parse(hex("47 05 0007 31 00 0003 00 0001"));
    assert.equal(command, 5);
    assert.deepEqual(records, [{dp: 49, type: 0, value: hex("00 0001")}]);
});

test("acesso por digital com hora", () => {
    const {timestamp, records} = parse(hex("6d 23 000d 00 6b3bb3f0 01 02 0004 00000001"));
    assert.equal(timestamp, 0x6b3bb3f0);
    assert.deepEqual(records, [{dp: 1, type: 2, value: hex("00000001")}]);
});

test("destrancada", () => {
    assert.deepEqual(parse(hex("4b 05 0005 39 01 0001 01")).records, [{dp: 57, type: 1, value: hex("01")}]);
});

test("todo corte de uma mensagem boa é recusado, sem exceção", () => {
    for (const whole of [hex("6d 23 000d 00 6b3bb3f0 01 02 0004 00000001"), hex("47 05 0007 31 00 0003 00 0001")]) {
        for (let size = 0; size < whole.length; size++) {
            assert.equal(parse(whole.subarray(0, size)), undefined);
        }
    }
});

test("lixo nunca gera exceção", () => {
    for (let i = 0; i < 200_000; i++) {
        const size = i % 24;
        const body = Buffer.from(Array.from({length: size}, () => Math.floor(Math.random() * 256)));

        if (size >= 4) {
            body.writeUInt16BE(size - 4, 2);
            body[1] = i % 2 ? 0x05 : 0x23;
        }

        parse(body);
    }
});

/** Formato das capturas, com horários e senhas inventados. */
test("criar senha de uso único", () => {
    const request = {id: 0x0102, start: 0x6b3bb3f0, end: 0x6b3d0570, password: "123456"};
    assert.deepEqual(
        record(24, RAW, temporaryPassword(request)),
        hex("18 00 001b 0102 00010000 6b3bb3f0 6b3d0570 00 00 0000 0000 01 313233343536"),
    );
    assert.equal(request.end - request.start, 86_400);
});

test("criar senha periódica", () => {
    const request = {id: 0x2101, start: 0x6b3bb3f0, end: 0x6d1ce770, days: [0, 1, 2, 3, 4, 5, 6], from: [0, 0], to: [23, 59], password: "654321"};
    assert.deepEqual(
        record(24, RAW, temporaryPassword(request)),
        hex("18 00 001b 2101 00010000 6b3bb3f0 6d1ce770 02 7f 0000 173b 00 363534333231"),
    );
    const some = temporaryPassword({...request, id: 0x2102, days: [0, 1, 2], from: [7, 0], to: [15, 0], password: "112233"});
    assert.deepEqual(some.subarray(14), hex("02 07 0700 0f00 00 313132323333"));
});

test("apagar senha temporária", () => {
    assert.deepEqual(record(25, RAW, deleteTemporaryPassword(0x2101)), hex("19 00 0006 2101 00010001"));
});

test("senha dinâmica e a resposta dela", () => {
    assert.deepEqual(dynamicPassword(0x6b3bb51c, "12345678"), hex("6b3bb51c 3132333435363738"));
    const {command, records, data} = parse(hex("32 c1 0001 00"));
    assert.deepEqual([command, records.length, data], [0xc1, 0, hex("00")]);
});

test("lista de chaves", () => {
    assert.deepEqual(parseList(hex("00 0a 02 81")), [1, 3, 16, 23]);
    assert.deepEqual(parseList(hex("")), []);
    assert.deepEqual(parseList(hex("00")), []);
});
