# Company Expense Reimbursement Policy

## 1. Meals
- **Rule 1.1**: Meal expenses are reimbursed up to ₹800 per employee per calendar day across all meal bills submitted for that date. Any meal bill that causes the cumulative daily meal total to exceed ₹800 must be rejected.
- **Rule 1.2**: Alcohol, tobacco, and personal entertainment items are strictly non-reimbursable. Claims containing these items must be rejected.

## 2. Local Cabs & Conveyance
- **Rule 2.1**: Cab rides are reimbursed only for airport transfers or for trips taken after 21:00 (9:00 PM) and before 06:00 (6:00 AM) for official work. Daytime non-airport cab rides must be rejected.
- **Rule 2.2**: Cab receipts must include the trip date, pickup/drop time or airport indicator, and total fare.

## 3. Hotel Accommodation
- **Rule 3.1**: Hotel stays up to ₹4,000 per night are auto-approved when accompanied by a valid GST invoice within the employee's travel dates.
- **Rule 3.2**: Hotel bills exceeding ₹4,000 per night require prior manager approval (`manager_approval = true`). Without prior approval, the claim must be rejected.

## 4. Train & Intercity Travel
- **Rule 4.1**: Train travel is reimbursed for 3AC or Chair Car for grades L1–L2, and 2AC or Executive Chair Car for grades L3–L5. Higher-class bookings without prior manager approval must be rejected.
- **Rule 4.2**: Travel dates on the ticket must fall within the approved `travel_start` and `travel_end` window on the claim form.

## 5. Documentation, Missing Fields & Duplicates
- **Rule 5.1**: Every expense bill must clearly state the vendor name, bill date, total amount (> 0), category, and a valid GST number (for hotels/restaurants/cabs where applicable). If any required field is missing or illegible, the claim must be marked `needs_more_info`.
- **Rule 5.2**: Duplicate bill submissions (matching vendor, bill number, bill date, and amount) are strictly prohibited and must be rejected immediately.

## 6. Kickoff Policy Additions
<!-- Add the 2-3 new rules announced at 09:00 kickoff below using Rule 6.1, Rule 6.2, ... -->
- **Rule 6.1**: (Placeholder) Update at kickoff if weekend claims or additional category caps are announced.
