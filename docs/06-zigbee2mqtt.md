# 6. Zigbee2MQTT e Home Assistant

## Zigbee2MQTT

Testado com o Zigbee2MQTT 2.14.4, no [app do Home Assistant](https://github.com/zigbee2mqtt/hassio-zigbee2mqtt). Na aba de configuração do app, ou no `configuration.yaml`:

```yaml
serial:
  port: tcp://IP_DO_HUB:6638
  adapter: ember
  baudrate: 115200
  rtscts: false
```

Na primeira partida:

- **Canal:** escolha um longe dos canais de 2,4 GHz do seu Wi-Fi. Com o Wi-Fi em 1, 6 e 11, o Zigbee 25 é uma boa escolha. Trocar depois pode exigir parear tudo de novo.
- **Chave de rede, PAN ID e PAN ID estendido:** deixe o Zigbee2MQTT gerar.

No log, o coordenador aparece como `EmberZNet` 7.5.1.

### Deixe-o voltar sozinho

Por ser Wi-Fi, uma queda vai acontecer algum dia. O `zbridge` reinicia o chip depois de 45 segundos sem rede e volta em seguida. O Zigbee2MQTT, porém, desiste depois de algumas tentativas. Ligue o [watchdog](https://www.zigbee2mqtt.io/guide/installation/15_watchdog.html):

- no app, `watchdog: default` na configuração, e a chave **Watchdog** na tela do app;
- fora dele, a variável de ambiente `Z2M_WATCHDOG=default` e reinício automático do serviço.

O Supervisor também para de tentar depois de algumas falhas seguidas. Uma automação que inicie o app quando ele estiver parado há alguns minutos resolve o resto.

## Sirene, LEDs e som no Home Assistant

Copie [extras/home-assistant/hub_mca1002.yaml](../extras/home-assistant/hub_mca1002.yaml) para a pasta `packages` da sua configuração e troque `IP_DO_HUB` pelo endereço do hub. O IP do Home Assistant precisa estar no `allow`. Se você ainda não usa pacotes, acrescente ao `configuration.yaml`:

```yaml
homeassistant:
  packages: !include_dir_named packages
```

| Entidade | O que faz |
|---|---|
| `switch.hub_mca1002_alarme` | sirene por 60 segundos no volume máximo; desligar cala na hora |
| `switch.hub_mca1002_som` | desligado é o modo silencioso, que cala também a sirene |
| `switch.hub_mca1002_leds` | LEDs |

O hub atende **uma conexão HTTP por vez**. Por isso o pacote lê os estados em sequência. A plataforma `rest` do Home Assistant lê em paralelo e dá erro.

### Sem Home Assistant

| Endereço na porta 9638 | `GET` | `POST` |
|---|---|---|
| `/siren` | `{"on":true,"remaining":42,"silent":false}` | `on [SEGUNDOS [VOLUME]]` ou `off` |
| `/silent` | `{"on":false}` | `on` ou `off` |
| `/led` | `{"on":true}` | `on` ou `off` |
| `/metrics` | métricas do Prometheus | |

```
curl -d "on 5 30" http://IP_DO_HUB:9638/siren
```

`/metrics` aceita os IPs do `metrics-allow`; os outros, os do `allow`.

## Alertas

Regras para Prometheus ou VictoriaMetrics:

```yaml
groups:
  - name: zbridge
    rules:
      - alert: ZbridgeForaDoAr
        expr: up{job="zbridge"} == 0
        for: 5m
      - alert: ZbridgeEmTeste
        expr: zbridge_trial == 1
        for: 24h
      - alert: ZbridgeSemCliente
        expr: zbridge_client_connected == 0
        for: 10m
      - alert: ZbridgePerdendoBytes
        expr: increase(zbridge_uart_overruns_total[15m]) + increase(zbridge_uart_dropped_bytes_total[15m]) > 0
```

## Fechadura Intelbras MFR 7000

O Zigbee2MQTT não a conhece. O complemento em [extras/mfr-7000](../extras/mfr-7000/) acrescenta o suporte, sem modificar o Zigbee2MQTT.

Próxima página: [Voltar ao original](07-voltar-ao-original.md)
