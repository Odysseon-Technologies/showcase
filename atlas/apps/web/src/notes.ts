/**
 * What each word in ATLAS means, in one place. A label, column, button or menu entry whose text stands here gets a short
 * note on hover, and the same notes are listed by "Explain this page". One text has one meaning on every page: give a
 * label another name before giving it a second meaning.
 */
const NOTES: Record<string, string> = {
  // Pages
  Overview: "The state of your stock today, and what to do next.",
  Import: "Load your files: products, locations, supplier terms, sales, stock and open orders.",
  Inventory: "What is on the shelf and on its way, for each product and location.",
  "Stock health": "Finds stock that does not sell, late orders and days without stock.",
  Forecasts: "How much each product is expected to sell in the coming days.",
  Planner: "Turns a forecast into order quantities. You can change any of them.",
  Approvals: "A second person checks a plan here, approves it and exports the order list.",
  Evaluation: "Shows how wrong the forecasts were on past weeks, so you know how far to trust them.",
  Scenarios: "Replays past sales to compare two ways of ordering. Nothing real is changed.",
  Settings: "Safety stock, calendar, supplier terms, people and passwords.",

  // Words used on many pages
  SKU: "Your own code for one product.",
  Location: "A shop or warehouse that holds stock.",
  Unit: "What one piece of stock is counted in, such as a bag or a kilogram.",
  Supplier: "The company you buy this product from.",
  "Search SKU or name": "Type part of a product code or name to shorten the list.",
  "Search SKU": "Type part of a product code to shorten the list.",
  "Find a SKU": "Type part of a product code or name to shorten the list of products.",
  Show: "Limits the list to one kind of line.",
  Status: "How far this item has come.",

  // Overview
  "Usable stock value": "What the stock you can sell is worth at the supplier's price. Reserved and unusable units are left out.",
  "SKUs at risk of shortage": "Products expected to run out within the supplier's lead time plus the days between two orders.",
  "Planned order cost": "What the latest plan would cost if you ordered all of it.",
  "Forecast age": "Days since the last sale the forecast has seen. An old forecast misses recent changes.",

  // Import
  Data: "The kind of file. Import them in the order of their numbers, because later files refer to earlier ones.",
  "CSV or XLSX file, up to 20 MB": "A table from a spreadsheet or shop system. The first row holds the column names.",
  "Check file": "Reads every row and lists the problems. Nothing is saved yet.",
  "Download template": "An empty file with the right column names for this kind of data.",
  "Use these columns": "Checks the file again with the columns you matched.",
  "Rows in file": "All rows below the column names.",
  "Valid rows": "Rows without a problem. Only these are saved, except returns.",
  "Rows with problems": "Rows that will be left out. Correct them in your file and import it again.",
  Rows: "All rows of the file.",
  Problems: "Rows that were left out because something in them was wrong.",
  Problem: "What is wrong in this row.",
  "Latest file": "The newest file of this kind.",
  Uploaded: "The day this file was last sent to ATLAS.",

  // Inventory
  "Stock as of": "Shows the stock as it was counted on or before this day. Empty: the newest count.",
  "SKU and location pairs": "One product in one location is one pair. A product in two shops counts twice.",
  "Stale counts": "Stock counts that are too old to trust. The planner does not order from them.",
  "On hand": "Units on the shelf when the stock was counted.",
  Reserved: "Units already promised to a customer.",
  Usable: "On hand, less the units that are reserved or cannot be sold.",
  Inbound: "Units ordered from a supplier and due on or after the day shown. Late ones stand under Overdue inbound.",
  "Next arrival": "The day the next open order is due.",
  "Overdue inbound": "Units that should have arrived already. Ask the supplier.",
  "Counted on": "The day of the stock count behind these numbers.",

  // Stock health
  "Sales period": "How many past days of sales are used to judge the stock.",
  "Enough stock for": "Stock that lasts longer than this counts as too much.",
  "Stock without a sale": "Money in products that did not sell once in the chosen period.",
  "Late purchase orders": "Open orders whose arrival day has passed.",
  "Share of days without stock": "Of all recorded days, the share on which a product was sold out.",
  "Sold goods with only one supplier": "If that supplier fails, you have no other source for these goods.",
  "Days without stock": "Days on which the product was sold out, so sales were lost.",
  "Recorded days": "Days in the period for which there is a sales record.",
  "Days it will last": "How many days this stock lasts at the pace of recent sales.",
  "Last sale": "The last day on which this product was sold here.",
  "Purchase order": "The number and line of the order you gave the supplier.",
  "Still open": "Units of this order line that have not arrived.",
  Expected: "The day the goods should have arrived.",
  "Days late": "Days since the expected arrival.",
  "SKUs sold": "Products from this supplier that sold in the period.",
  "Share of cost": "This supplier's part of the purchase cost of everything you sold.",
  "SKUs with no other supplier": "Products only this supplier can deliver.",
  "Their share of cost": "The part of your purchase cost that depends on this supplier alone.",

  // Forecasts
  "Forecast run": "One calculation for all products. A new run uses newer sales.",
  "New forecast": "Starts a calculation with your latest sales. It changes no order.",
  "Run forecast": "Tests several models on past weeks and chooses one for each product and location.",
  "Cancel run": "Stops this calculation. Earlier forecasts stay.",
  "Days ahead": "How far the forecast looks into the future.",
  "Use sales up to": "Leaves out sales after this day, as if you stood on it. Useful to check the past.",
  History: "How many past days the chart shows. The forecast itself does not change.",
  Model: "The way this forecast was calculated. Usually the one closest to real sales in past weeks. Slow sellers and new products follow simpler rules.",
  "Stockout days": "Days without stock. Sales look low on them although people wanted to buy.",

  // Planner and approvals
  Plan: "A saved list of suggested orders. A draft can be changed. Changing an approved plan opens a new revision.",
  "New plan": "Calculates what to order from a forecast. Nothing is sent to a supplier.",
  "Create plan": "Calculates the quantities and saves them as a draft.",
  Forecast: "The forecast this plan is calculated from.",
  "Demand change (%)": "What if people buy more or less than expected? 10 means ten percent more.",
  "Extra supplier delay (days)": "What if suppliers deliver later than agreed? Adds these days to every delivery.",
  Budget: "The most you want to spend. When money is short, ATLAS leaves as few needed units uncovered as it can, and units of products about to run out count double.",
  "Safety stock (days)": "Extra stock for surprises, in days of normal sales. More means fewer shortages and more money on the shelf.",
  "Planning date": "The day you place the orders. It must be a day the forecast covers.",
  "Order cost": "The price of all orders in this plan, after the budget limit and your changes. Orders in another currency are left out.",
  "Lines to order": "One line is one product for one location.",
  "Shortages expected": "Lines where stock is expected to run out.",
  Withheld: "Lines without a suggestion, because data is missing or too old.",
  "Lines withheld": "Lines without a suggestion, because data is missing or too old.",
  "Compare budgets": "Shows how much of the need is covered if you spend less.",
  "Plan cost": "The price of all orders in the plan. Orders in another currency are left out.",
  Decision: "Order, wait, or withheld when the data is not good enough to decide.",
  Order: "Units to order, rounded up to full packs and to the supplier's minimum.",
  Cost: "Units to order times the supplier's price. In the planner, the line below compares it with the most expensive line.",
  "Days of cover": "How many days the usable stock lasts at the expected pace of sales. The line below is full when that covers the supplier's lead time, and red when it does not.",
  "Shortage from": "The first day on which stock is expected to run out.",
  Notes: "Reasons to look at this line more closely.",
  "Order quantity": "Your own quantity. It must fit the pack size and the supplier's minimum.",
  "Save change": "Saves your quantity in this draft. On an approved plan it opens a new draft revision, and the approved one stays as it was.",
  Revision: "Counts the versions of a plan. An approval belongs to one revision only.",
  "Made by": "The person who made this revision. Someone else must approve it.",
  "Planned for": "The day the orders would be placed.",
  Approve: "Confirms this exact revision. You cannot approve a plan you made yourself.",
  "Approve plan": "Confirms this exact revision and records your name and the time.",
  "Export CSV": "Downloads the approved order list. ATLAS never sends it to a supplier.",
  Print: "Opens the print window for this one-page summary.",

  // Evaluation
  "Period error": "How far the total of a test period was off. This matters most for ordering. Lower is better. In tables, a full line equals the simple method, a short one beats it.",
  "Baseline period error": "The same error for the simple method. A useful model stays below it.",
  WAPE: "Error of the single days as a share of all sales. Lower is better.",
  "Baseline WAPE": "The same daily error for the simple method.",
  Bias: "Shows a lean to one side. Above zero: forecasts too high. Below zero: too low.",
  MAE: "The average miss in units per day. Lower is better.",
  "Baseline MAE": "The average miss of the simple method, in units per day.",
  Baseline: "The error of a simple method. A model is only worth using when it beats this.",
  Demand: "How a product sells: steadily (smooth) or only now and then (intermittent, lumpy).",
  Series: "How many product and location pairs are in this group.",

  // Scenarios
  "Days to replay": "How many of the last days of sales are played again.",
  "Starting stock": "Units on the shelf on the first day of the replay.",
  "Compare policies": "Runs both ways of ordering on the same past days. Nothing real is changed.",
  Measure: "What is compared between the two ways of ordering.",

  // Settings
  "Days between orders": "How often you order. The plan must last until the next order arrives.",
  "Save policy": "New plans use these values. Existing plans stay as they are.",
  "Event name": "A name your team will recognise, such as Diwali.",
  Kind: "What sort of day it is: holiday, promotion, closure or other.",
  "Known since": "The day you first knew about the event.",
  "Add event": "Adds the day to the calendar. The forecast does not use it yet.",
  "Lead time (days)": "Days from placing the order to its arrival.",
  "Minimum order": "The fewest units this supplier accepts.",
  "Most per order": "The most units this supplier delivers in one order.",
  "Pack size": "Units in one pack. Orders are rounded up to full packs.",
  "Unit cost": "The supplier's price for one unit.",
  Role: "Viewer: looks. Analyst: also forecasts. Planner: also imports, plans and exports. Approver: approves and exports. Admin: everything. Nobody approves their own plan.",
  "Two-step": "Whether signing in also needs a code from the person's phone.",
  "Add person": "Creates an account and shows a link you pass on. ATLAS sends no email.",
  "New password link": "Makes a one-time link with which this person chooses a new password.",
  "Reset two-step": "For a lost phone. The person sets up the code again.",
  "Turn off access": "This person can no longer sign in. Their past work stays.",
  "Set up two-step sign-in": "Adds a code from your phone to the password, so a stolen password is not enough.",
  "Recovery codes": "One-time codes for the day you lose your phone. Keep them somewhere safe.",

  // Sign in
  Workspace: "The short name of your company's space, for example chai-shop.",
};

export function noteFor(label: unknown): string | undefined {
  return typeof label === "string" && Object.hasOwn(NOTES, label) ? NOTES[label] : undefined;
}
