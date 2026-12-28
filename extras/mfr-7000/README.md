# Fechadura Intelbras MFR 7000 no Zigbee2MQTT

Suporte à MFR 7000 (`LC0001` / `REXENSE`) no Zigbee2MQTT oficial, sem fork. É opcional e não depende do hub: serve em qualquer adaptador `ember`.

| Arquivo | O que faz |
|---|---|
| `mfr7000_tunnel.mjs` | extensão: faz as mensagens da fechadura chegarem ao Zigbee2MQTT e saírem dele. Por padrão, o rádio e o Zigbee2MQTT descartam esse tipo de mensagem |
| `mfr7000.mjs` | conversor: traduz as mensagens em estado, acessos, alarmes, bateria e cadastros |
| `codec.test.mjs` | testes do formato das mensagens |

Em uso com o Zigbee2MQTT 2.14.4.

## Instalar

1. Ligue o código externo, que vem desligado. No `configuration.yaml` do Zigbee2MQTT:

   ```yaml
   advanced:
     enable_external_js: true
   ```

   **Com isso ligado, quem publica no tópico `zigbee2mqtt/` do MQTT ou abre a tela do Zigbee2MQTT consegue rodar código nele.** Proteja os dois com senha.

2. Reinicie o Zigbee2MQTT.
3. Na tela dele, em **Settings**, **Dev console**, crie o conversor externo `mfr7000.mjs` e a extensão externa `mfr7000_tunnel.mjs`, colando o conteúdo de cada arquivo. Outra forma é copiá-los para `external_converters` e `external_extensions`, ao lado do `configuration.yaml`.
4. Reinicie de novo e procure `Lock tunnel ready` no log.
5. Pareie a fechadura pelo menu dela, como no manual.

O Zigbee2MQTT reinicia uma vez, sozinho, a cada partida. O rádio só aceita o ajuste para a fechadura antes de a rede subir, e as extensões começam depois.

## Entidades

Com o aparelho renomeado para `fechadura`:

| Entidade | Significado |
|---|---|
| `lock.fechadura` | trancar e destrancar. O estado só muda quando a fechadura informa |
| `binary_sensor.fechadura_contact` | porta aberta ou fechada |
| `sensor.fechadura_last_access_method` | `fingerprint`, `pin`, `temporary_pin`, `dynamic_pin`, `tag`, `manual` ou `remote` |
| `sensor.fechadura_last_access_id`, `_user`, `_time` | credencial, pessoa e hora |
| `sensor.fechadura_last_alarm` | senha ou digital errada, violação, porta aberta demais, bateria baixa e outros |
| `sensor.fechadura_battery` | bateria |
| `binary_sensor.fechadura_tunnel` | ligado = os comandos chegam à fechadura |

## Cadastros

Publique em `zigbee2mqtt/NOME/set`. A senha de uma pessoa nunca trafega: ela é digitada na fechadura.

| Ação | Conteúdo |
|---|---|
| Cadastrar digital, senha ou tag | `{"credential_enroll": {"type": "fingerprint", "member_id": 1, "administrator": false}}` |
| Cancelar o cadastro | `{"credential_cancel": "CANCEL"}` |
| Apagar uma credencial | `{"credential_delete": {"type": "pin", "member_id": 1, "credential_id": 2}}` |
| Apagar a pessoa inteira | `{"member_delete": {"member_id": 1}}` |
| Dar nome a uma pessoa | `{"person_save": {"member_id": 1, "name": "Ana"}}` |

## Escolhas de segurança

- **Um comando nunca é repetido sozinho.** Sem confirmação da fechadura, o pedido falha e aparece no log. Nada fica na fila para abrir a porta depois.
- Só `LOCK` e `UNLOCK` são aceitos.
- A chave de destravamento remoto é criada no pareamento e fica no `database.db` do Zigbee2MQTT. **Ela entra nos seus backups:** guarde-os como guarda a chave de casa.

## O que falta provar na fechadura real

Trancar com a porta aberta, parte dos alarmes, os cadastros, as senhas temporárias com horário e as de 5 minutos, e a renovação mensal da chave. Tudo isso passou na simulação. Abrir, trancar, digital, senha e senha de uso único já funcionaram.

A extensão usa partes internas do Zigbee2MQTT. Se uma versão nova mudar essas partes, ela se desliga e escreve `Lock tunnel disabled` no log. O resto da rede não é afetado.

## Testes

```
npm install zigbee-herdsman@11.3.0 zigbee-herdsman-converters@26.139.0
node --test codec.test.mjs
```
