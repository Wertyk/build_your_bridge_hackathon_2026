# Countersign

Verificación del beneficiario en pagos a proveedores desde USDC a cuentas bancarias usando Stellar.

- [Página de la demo](https://countersign-vop.fly.dev/)
- [Demo de solo lectura](https://countersign-vop.fly.dev/app/)
- [Video de la demo, en inglés (2:54)](https://youtu.be/HSEW3YZLIQw)
- [README en inglés](README.md)

## El problema

En 2025, el fraude mediante correos electrónicos empresariales comprometidos causó
pérdidas denunciadas por 3.000 millones de dólares, según las cifras del FBI IC3.
[ABA Banking Journal](https://bankingjournal.aba.com/2026/04/fbi-cybercrime-losses-increased-26-in-2025/)

Desde octubre de 2025, los proveedores de servicios de pago de la zona euro
deben verificar el nombre del beneficiario antes de una transferencia SEPA.
[LSEG](https://www.lseg.com/en/insights/risk-intelligence/verification-of-payee-becomes-mandatory-new-regulatory-rules-in-eu-payments)

Si un atacante sustituye el QR de una factura, puede desviar un pago que se
autoriza sin verificar al titular de la cuenta.

## Cómo usa Stellar

- Gaian `parseQr` devuelve el nombre del titular. Countersign lo coteja con el
  registro de proveedores, bloquea cambios de cuenta y solicita las aprobaciones.
- Tras la aprobación humana en Fystack, su tesorería MPC envía USDC a la bóveda de
  pagos en la red de pruebas de Stellar. El lote tiene un tope aprobado en USDC.
- Countersign comprueba el XDR de Gaian, incluido el destino, el monto y el
  `MEMO_TEXT` del pedido. La bóveda firma, envía el pago mediante Horizon y
  devuelve el sobrante a la tesorería.
- El pasaporte enlaza las transacciones y registra la verificación, las
  aprobaciones, el pedido y los tipos de cambio. Reflector carece de precio
  para VND. El pasaporte muestra el tipo de Gaian y el tipo efectivo.

La demo reproduce transacciones confirmadas en la red de pruebas. Gaian simula
el abono en moneda local en su sandbox.

## Ejecutar la demo localmente

Necesitas Python 3.12, uv, Node.js 24 y npm. Ejecuta los comandos desde la raíz del repositorio.

```sh
uv sync
cd web && npm ci && npm run build && cd ..
COUNTERSIGN_MODE=replay REPLAY_SNAPSHOT=demo/replay/testnet-run-2026-12-11.json DB_PATH=./countersign.sqlite3 uv run uvicorn --factory countersign.entrypoints.app:create_app --port 8000
```

Abre [la página inicial](http://localhost:8000/) o [la aplicación](http://localhost:8000/app/).
La reproducción funciona sin credenciales de los proveedores.

Consulta el [README en inglés](README.md) para ver las transacciones, las pruebas,
la configuración del modo de prueba con proveedores y las licencias.
