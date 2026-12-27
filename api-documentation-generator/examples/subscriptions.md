# `Shipment subscriptions` · `1.0.0`

## API requests

### `POST /subscriptions`

Consumer → provider

`Register a callback for a shipment`
Operation `createSubscription`

- Request body · required
  - `application/json` · `object`
    - `orderNumber` · required · `string`
    - `callbackUrl` · required · `string` · `uri`

**Receiver responses**

- `201` · `Subscription created.`
  - `application/json` · `object`
    - `subscriptionId` · required · `string`

## Callbacks tied to a request

### `POST {$request.body#/callbackUrl}`

Provider → consumer

Triggered by `POST /subscriptions` · callback `onShipment`

`Receive the tracking number when the order ships`
Operation `receiveShipment`

- Request body · required
  - `application/json` · `object`
    - `orderNumber` · required · `string`
    - `trackingNumber` · required · `string`

**Receiver responses**

- `204` · `The receiver must return 204 with an empty body.`

## Independent webhooks

No operations declared.
