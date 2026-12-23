# Product

## The problem

Businesses that hold stock decide every week what to order, how much and when. Sales, stock, supplier terms and open orders sit in separate files. Too much stock ties up cash; too little loses sales. ATLAS joins those files, forecasts demand and proposes a purchase plan whose every number can be checked. A person approves it.

## Who uses it

| Role | Can do |
|---|---|
| Viewer | See everything in the workspace |
| Analyst | Also run forecasts and simulations |
| Planner | Also import data, make plans, change quantities and export approved plans |
| Approver | See everything, approve plans of others and export them |
| Admin | All of the above, change settings, and invite, change and remove members. An admin cannot approve their own plan. |

## How a plan is made

1. **Import** six files: SKUs, locations, supplier terms, sales, stock and open purchase orders. Columns with other names are matched on screen; ATLAS suggests, the person decides. Each file is checked first and written only after confirmation. The same file twice adds nothing. A file with refused rows can be uploaded again after the cause is gone, and the rest is then added. Sales files often list only the days with a sale, so ATLAS asks what the other days mean: nothing was sold, or not known. Several sales rows for one SKU, location and day are added up, so an export by invoice works; one day must not be split over two files, because the later file replaces it. Negative quantities are returns: they are left out and do not lower demand. The columns for stockouts, promotions and price are optional; without the stockout column ATLAS warns that demand can be understated.
2. **Forecast** 14 or 28 days. For each SKU and location, seven simple models are tested on three past periods and the one with the lowest error is used. Days marked as a promotion, and peaks that are over, are left out first. After a sudden, lasting change of the usual sales, the level since that change is used instead, and the reason says so. For items that sell on few days, the model that best matches the average is used, because a daily error would favour a forecast of zero. A day without a record is missing, not zero, unless the person who imported the file said that nothing was sold. A forecast is marked when newer sales were imported. A stockout day is left out, because sales on that day understate demand.
3. **Plan.** The rule is a periodic-review order-up-to policy:
   - Protection period = supplier lead time + days between orders.
   - Target = expected demand in the protection period + safety stock.
   - Position = usable stock + open orders that arrive in the protection period.
   - Order = target minus position, rounded up to the pack size and the minimum order, limited by supplier capacity. When only the minimum order or the pack size makes an order so large that the stock would last more than 180 days, the line says so.
4. **Budget**, if set: an exact search picks quantities that leave the least need uncovered. Lines with an expected shortage count double. When a plan is too large for the search, a most-urgent-first split is used and the plan says so. Orders priced in another currency keep their quantity and stay outside the budget, because ATLAS assumes no exchange rate; the plan says how many there are.
5. **Override** with a reason, **approve** by a second person, **export** as CSV.

An order is withheld, with the reason, when the stock count is missing or too old, there is no supplier, or there is no usable forecast. ATLAS does not guess.

## Industry packs

A pack sets units, days between orders, safety stock and the default horizon. Two exist: wholesale distributor and restaurant group. A new industry needs a new pack, not a copy of the code. A workspace can override its policy in Settings, for everything or for one SKU or location.

## What it is not

- Not an ERP, accounting or warehouse system.
- Not an ordering system. It sends nothing to suppliers.
- Not a promise of accuracy or savings. See [EVALUATION.md](EVALUATION.md) for what was measured.

## Limits of the method

- Safety stock is a number of days of demand, not a promised service level.
- Unmet demand counts as lost, not delivered later.
- A supplier's minimum and most per order count for each SKU and location on its own. Together, the orders of several locations can exceed what the supplier delivers.
- One supplier per SKU, the cheapest. Orders are not split.
- Shelf life, storage space, substitutes, and price effects are not modelled. A plan can use spare stock of other locations before it orders, but it does not know what a move costs.
- Days marked as a promotion are left out of the forecast. Planned promotions and calendar events are stored, but they do not raise it.

What is built, checked and left out: [STATUS.md](STATUS.md).
