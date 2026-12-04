Xiaoheng (Olivia) Zhu · TODO-email@example.com

# BTC short-horizon alpha

Live capture of Binance BTCUSDT spot and USDⓈ-M perpetual market data, a 1-second
research grid built from it, and an honest evaluation of 5 s and 30 s mid-price forecasts.

*(Work in progress — full write-up to follow.)*

## Layout

```
collector/      live WebSocket collector (runs on a Tokyo VPS under systemd)
btcalpha/       research package: grid building, features, CV, metrics
DECISIONS.md    running log of choices, dead ends and the research question
```
