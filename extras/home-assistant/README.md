# Sirene, som e LEDs do hub no Home Assistant

`hub_mca1002.yaml` é um [pacote](https://www.home-assistant.io/docs/configuration/packages/) com três interruptores. Troque `IP_DO_HUB`, que aparece duas vezes, pelo endereço do hub, e ponha o IP do Home Assistant no `allow` do `zbridge`.

| Entidade | O que faz |
|---|---|
| `switch.hub_mca1002_alarme` | sirene por 60 segundos no volume máximo |
| `switch.hub_mca1002_som` | desligado = modo silencioso |
| `switch.hub_mca1002_leds` | LEDs |

Para outra duração ou volume, troque `on 60 100` por `on SEGUNDOS VOLUME`. Se mudar os segundos, mude também o `61` do gatilho, que atualiza o estado quando a sirene para sozinha.

Os estados são lidos uma vez por minuto, um de cada vez, porque o hub atende uma conexão HTTP por vez. Pelo mesmo motivo, não use a plataforma `rest`, que lê em paralelo.

Depois de copiar o arquivo, confira a configuração em **Ferramentas do desenvolvedor** e reinicie o Home Assistant.
