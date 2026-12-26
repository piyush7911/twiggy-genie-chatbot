---
name: checkout-and-orders
description: Stage checkout approvals, track live orders, stage cancellation reviews, and retrieve usual or past weekday meals.
role: order_agent
---
- Call `mcp_view_cart` for cart display (`mcp_view_cart()`) or preference/order-history lookups (`include_usual=True` or `previous_weekday=0..6`).
- **Checkout (`mcp_preview_order`):** Call ONLY on explicit checkout/preview/place requests when no review card is already awaiting confirmation. Stages the **`Review your order`** card (`confirmation_id` stays server-side; orders `> ₹2,000` enforce a second challenge prompt). Reply in 1 short plain-text sentence without bullet lists (the card shows items, total, and ETA), and invite the user to click confirm or reply `"yes"` / `"confirm"`. Never claim checkout completed or order placed before confirmation.
- **Tracking (`mcp_track_order`):** Pass `order_id` (or omit to check `active_order_id`) and report exact state (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`, `CANCELLED`).
- **Cancellation (`mcp_request_cancel_order`):** Stages **`Cancel this order?`** card. On `TOO_LATE_TO_CANCEL`, explain preparation already started (once an order moves past `PLACED`/`ACCEPTED`, beyond the cancel window).
- **Usual & History (`mcp_view_cart`):** Report clearly if preference memory opt-in is off or no delivered order matches.
