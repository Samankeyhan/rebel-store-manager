"""Error hierarchy for db/, mapped to HTTP statuses by api/main.py.
`AppError` (base, subclasses ValueError), `NotFoundError`, `ValidationError` (optional `field`), `InsufficientStockError` (`item_name`, `needed`, `available`), `ConflictError`.

Every error carries a stable `code` (an `ErrorCode`) and a `details` dict, sent
to the client next to the English message. The UI decides what to show from the
code and details, never from the message text; messages may be reworded freely.
Each class has a default code; raise sites the UI tells apart pass a specific one."""

from enum import StrEnum


class ErrorCode(StrEnum):
    """Stable error codes. The details each specific code carries:

    MONTH_ALREADY_SETTLED            jalali_year, jalali_month, settlement_id (None if unknown)
    ORDER_NOT_PAID                   order_id, status
    ORDER_ALREADY_SETTLED            order_id, settlement_id
    DATE_IN_FUTURE                   today (YYYY-MM-DD); field says which date
    PAYMENT_METHOD_INACTIVE          payment_method_id
    PAYMENT_METHOD_REQUIRED          - (field payment_method_id): a new or corrected order has no payment method (none
                                     given, or none and the channel has no default); orders before this rule may have none
    PAYMENT_METHOD_NOT_FOUND         payment_method_id
    PAYMENT_METHOD_RULE_PENDING      pending_count
    PAYMENT_METHOD_DUPLICATE_NAME    entity, existing_id
    SETTLEMENT_MONTH_NOT_ENDED       jalali_year, jalali_month, month_end
    SETTLEMENT_NOTHING_PENDING       jalali_year, jalali_month
    SETTLEMENT_RACED                 -
    SETTLEMENT_CONFLICT              -
    SETTLEMENT_DATE_BEFORE_MONTH_END jalali_year, jalali_month, month_end
    SETTLEMENT_DATE_BEFORE_PAID      latest_paid_date
    SETTLEMENT_WHOLE_MONTHS_ONLY     -
    SETTLEMENT_ORDER_WRONG_METHOD    order_id
    SETTLEMENT_NOT_MONTHLY           -
    PERIOD_CLOSED                    closing_id, period_end (the LATEST closing's), date (the day that hit it: on or
                                     before period_end)
    SHARE_SUM                        total_basis_points: the shares of a set do not add up to 100%
    SHARE_MONTH_PAST                 jalali_year, jalali_month: the shares of an ended month cannot change
    SHARE_SET_NOT_DELETABLE          set_id: the first share set, or one of a month that has started in the past
    PARTNER_HAS_SHARE                partner_id: deactivating a partner who still has a share this month or later
    PARTNER_MOVEMENT_FROM_PAYOUT     movement_id, distribution_id: a withdrawal made from an old payout is read-only
    CLOSING_NOT_AFTER_LAST           period_end (the latest closing's): a closing must end after it
    CLOSING_NOT_LATEST               closing_id, latest_id: only the latest closing can be reopened
    CLOSING_ALREADY_REOPENED         closing_id
    BANK_MONTH_NOT_ENDED             jalali_year, jalali_month, month_end: a bank balance is saved only for a month that has ended
    EXPENSE_FROM_LOAN                loan_id: an expense made by a loan (its fee or an interest part) changes only through the loan
    LOAN_HAS_PAYMENTS                loan_id, payment_count: a loan with payments cannot be deleted and its terms cannot change
    LOAN_PRINCIPAL_EXCEEDED          loan_id, remaining: the principal part is more than the loan still owes
    LOAN_PAYMENT_BEFORE_RECEIVED     loan_id, received_day: no payment or deposit release before the day the loan was received
    CATEGORY_IN_USE                  item_count
    CATEGORY_HAS_SUBCATEGORIES       -
    CATEGORY_PARENT_INACTIVE         -
    CATEGORY_DUPLICATE_NAME          entity, existing_id
    NAME_DUPLICATE                   entity (product, material, supplier, partner, packaging_kit,
                                     expense_category), existing_id (None if unknown): the name's
                                     spelling-normalized key already exists (db/names.py)
    PRODUCT_NO_RECIPE                product_id, product_name
    PRODUCT_NO_UNIT_COST             product_id, product_name
    MATERIAL_NO_UNIT_COST            material_id, material_name: a service waste needs the material's unit cost first («ثبت بها»)
    COST_ALREADY_SET                 item_type (MATERIAL | PRODUCT), item_id, item_name, unit_cost (the cost it has), cost_per
    COST_CHANGED                     item_type, item_id, item_name, unit_cost (the cost it has now, null if none), cost_per:
                                     «اصلاح بها» was made against a cost that is no longer the current one
    SUPPLIER_NOT_FOUND               supplier_id
    AMOUNT_TOO_LARGE                max (MAX_MONEY, db/constants.py); the amount's size is over it,
                                     above or below zero; field says which amount
    QUANTITY_NOT_WHOLE               -
    QUANTITY_OUT_OF_RANGE            min, max (None when that side has no bound)
    PAID_DATE_NOT_ALLOWED            -
    PACKAGING_KIT_NOT_FOUND          packaging_kit_id
    PACKAGING_KIT_INACTIVE           packaging_kit_id
    ORDER_DISCOUNT_TOO_LARGE         amount, items_total (field order_discount.amount): the order discount is more than the
                                     items after their own discounts
    DISCOUNT_REASON_NOT_FOUND        discount_reason_id
    DISCOUNT_REASON_INACTIVE         discount_reason_id, discount_reason_name: a new discount names a deactivated preset
    BACKUP_FAILED                    reason (disk_full | locked | integrity | folder | unknown)
    STOCKTAKE_STALE                  items: [{item_type, item_id, item_name, expected, actual}] whose live
                                     stock differs from the system_quantity the count was made against
    ORDER_ALREADY_VOIDED             order_id, voided_at (UTC), replaced_by_order_id (None when not corrected)
    ORDER_HAS_RETURN                 order_id, status (CANCELLED | REFUNDED): a return was recorded; no void
    ORDER_NOT_COMMITTED              order_id, status: a DRAFT committed nothing, so there is nothing to void
    STOCKTAKE_AFTER_SALE             order_id, item_type, item_id, item_name, stocktake_date (local day): a count
                                     recorded after the sale already took this item's stock as it was
    VOID_REASON_REQUIRED             - (field reason)
    ORDER_BULK_NOT_ELIGIBLE          ineligible: [{order_id, invoice_number, status}]: a bulk status change found orders
                                     that are not in the status it moves from (PAID for PAID -> COMPLETED); nothing changed
    ORDER_EDIT_NOT_ALLOWED           order_id, status, fields (the money/date fields asked for): a light edit of
                                     amounts or dates on an order that is not PENDING/PAID/COMPLETED and committed
    ORDER_RETURN_NOT_ALLOWED         order_id, status (the order's), target (CANCELLED | REFUNDED): the order cannot be
                                     cancelled or refunded from its status, or it already was
    ORDER_DUPLICATE_ITEM             index (0-based line), product_id (field items.N.product_id): an order edit sent two
                                     lines of one product (an order has one line per product)
    RECIPE_CHANGED_SINCE_SALE        order_id, product_id, product_name, changed_at (UTC moment of the first recipe
                                     change after the sale; None = the recipe history of that sale is unknown): an
                                     order edit would give back materials of made units by a recipe that is not the
                                     one they were made with
    PRODUCT_INACTIVE                 index (0-based line), product_id, product_name (field items.N.product_id): an order
                                     edit adds units of an archived product
    SUPPLIER_REQUIRED_FOR_CREDIT     - (field supplier_id): a purchase not paid in full needs a supplier
    SUPPLIER_PAYMENT_EXCEEDS_DUE     purchase_id (the purchase invoice), outstanding: an allocation is larger than what
                                     the purchase still owes
    SUPPLIER_PAYMENT_EXCEEDS_BALANCE supplier_id (None: purchases with no supplier), outstanding: a payment larger than
                                     everything owed to that supplier (no advances)
    SUPPLIER_PAYMENT_SUPPLIER_MISMATCH purchase_id, supplier_id (the purchase's): it is not that supplier's purchase
    SUPPLIER_PAYMENT_ALLOCATION_MISMATCH amount, allocated: the allocations do not add up to the payment
    SUPPLIER_PAYMENT_BEFORE_PURCHASE purchase_id, purchase_date (local day): a payment day before the day of a purchase
                                     it pays
    SUPPLIER_PAYMENT_NOT_FOUND       payment_id
    PURCHASE_NOT_FOUND               purchase_id (the purchase invoice)
    PURCHASE_DUPLICATE_ITEM          index (0-based line), item_type (MATERIAL | PRODUCT), item_id (field
                                     lines.N.item_id): the same item is already on this purchase
    SERVICE_PURCHASE_NEEDS_TOTAL     index, material_id, material_name (field lines.N.total_paid): a service line of
                                     total 0 would erase the service's price
    PURCHASE_ALREADY_CANCELLED       purchase_id, cancelled_at (UTC), replaced_by_purchase_id (None when not corrected)
    PURCHASE_HAS_PAYMENTS            purchase_id, paid, payment_ids, shared (1 when a payment also pays another
                                     purchase): payments block the change (a cancel without with_payments, a shared
                                     payment, or a correction's allocations that cannot move)
    PURCHASE_STOCK_USED              purchase_id, line_index, item_type, item_id, item_name, current_stock,
                                     quantity_bought: less stock is left than the line brought in
    STOCKTAKE_AFTER_WASTE            movement_id, item_type, item_id, item_name, stocktake_date (local day): a count
                                     recorded after the waste entry already took the item's stock as it was
    STOCKTAKE_AFTER_PURCHASE         purchase_id, line_index, item_type, item_id, item_name, stocktake_date (local day):
                                     a count recorded after the purchase already took the item's stock as it was
    PURCHASE_COST_CHANGED_SINCE      purchase_id, line_index, item_type, item_id, item_name, later: [{reason,
                                     movement_id, date, purchase_id, invoice_number}], cost_changed_without_movement
                                     (0/1): the line is no longer the item's latest cost event
    PURCHASE_COST_HISTORY_UNKNOWN    purchase_id, line_index, item_type, item_id, item_name: a line recorded before
                                     the cost history was kept (no snapshot, or a stock line with no movement link)
    PURCHASE_CORRECTION_BELOW_PAID   purchase_id, paid, new_total (field lines): the corrected total is below what
                                     was already paid
    CONSIGNEE_INACTIVE               consignee_id, consignee_name: a hand-over to a deactivated consignee
    CONSIGNMENT_DUPLICATE_ITEM       index, product_id (field lines.N.product_id): the same product twice on one
                                     hand-over, or the same line twice in one return or edit
    CONSIGNMENT_ALREADY_CANCELLED    consignment_id, cancelled_at (UTC)
    CONSIGNMENT_HAS_ACTIVITY         consignment_id, returns, sales, first_activity_date (local day, None without):
                                     the hand-over already has returns or active sales, which blocks a cancel, a
                                     later day, or a new price on a line that was sold
    STOCKTAKE_AFTER_HANDOVER         consignment_id, item_type, item_id, item_name, stocktake_date (local day): a count
                                     recorded after the hand-over already took the item's stock as it was
    CONSIGNMENT_LINE_MISMATCH        index, consignment_line_id: not a line of that consignee's (or that hand-over's)
                                     active hand-over
    CONSIGNMENT_QUANTITY_EXCEEDS_OUT index, consignment_line_id, product_id, product_name, out, requested: more units
                                     than the line still has out (quantity - sold - returned)
    CONSIGNMENT_DATE_BEFORE_HANDOVER index, consignment_id, handover_date (local day), date (field return_date or
                                     sale_date): a return or a sale dated before the hand-over day
    CONSIGNMENT_ORDER_LOCKED         order_id, action (status, bulk_status, edit, return, paid_date, correct): a
                                     consignment sale takes none of the ordinary order actions; only its text fields
                                     change, and a void undoes it
    CONSIGNMENT_SALE_HAS_PAYMENTS    order_id, paid, payment_ids: the sale has consignee payments allocated to it, so it
                                     cannot be voided until those payments are deleted
    CONSIGNEE_PAYMENT_EXCEEDS_BALANCE consignee_id, amount, balance: more than the consignee owes (no advances)
    CONSIGNEE_PAYMENT_EXCEEDS_DUE    index, order_id, due, requested: an allocation above what its sale still owes
    CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH amount, allocated: the allocations do not add up to the payment
    CONSIGNEE_PAYMENT_ORDER_MISMATCH index, order_id: not an open consignment sale of that consignee
    CONSIGNEE_PAYMENT_BEFORE_SALE    index, order_id, sale_date (local day), payment_date (local day): a payment dated
                                     before the sale it pays
    ORDER_NOT_SHORT                  - : an order was recorded as waiting for materials (awaiting_materials) but every
                                     product and material it needs is in stock
    ORDER_AWAITING_MATERIALS         order_id, action (status, bulk_status, refund, correct, edit_postage): the order is
                                     paid but waits for materials (stock_committed 0), so it cannot be marked completed,
                                     refunded or corrected, and its postage (taken when it is fulfilled) is not edited
    ORDER_NOT_AWAITING               order_id, status, stock_committed: «ساخت و ارسال» takes only orders that wait for
                                     materials (PENDING or PAID, stock_committed 0)
    STOCK_WANTED_BY_WAITING          orders: [{order_id, invoice_number, items: [{item_type, item_id, item_name, unit,
                                     needed, missing}]}]: the write would leave these waiting orders shorter (oldest
                                     first); nothing was written. Send X-Take-Waiting-Stock to take the stock anyway
    FULFIL_STOCK_SHORT               orders: [{order_id, invoice_number, shortages: [{item_type, item_id, item_name, unit,
                                     needed, available, missing, sources}]}]: the stock still does not cover the listed
                                     orders (oldest first, each order after the stock the older ones take)
    FULFIL_DATE_BEFORE_ORDER         order_id, order_day (local day) (field fulfil_date): the booking day is before the
                                     day the order was made
    SAZITO_ORDER_CHANGED             sazito_id: the order changed on Sazito since the screen read it; read it again
    SAZITO_ORDER_WRONG_STATE         sazito_id, state (NEW | CONFIRMED | IGNORED), order_id (None without one): it was already
                                     confirmed or ignored (a double click, someone else), or it is not in the state this needs
    SAZITO_ORDER_BLOCKED             sazito_id, issues: the codes of `sazito_orders.ISSUES` that still stop the confirmation
    SAZITO_NOT_CONNECTED             reason (not_set_up: the server has no key | no_start: the start moment is not set or has not come)
    SAZITO_PULL_TOO_SOON             retry_after_seconds: Sazito was read a moment ago, or asked to be left alone
    SAZITO_LINK_REFUSED              order_id, reason (channel | status | has_number): not an order this one can be linked to
    AUTH_REQUIRED                    no_users (true: nobody can log in yet, the first «مدیر» is made on the machine with
                                     tools/users): no session, or it ended (401)
    LOGIN_FAILED                     - : wrong username or password, or a deactivated user; never says which (401)
    LOGIN_LOCKED                     retry_after_seconds: too many wrong passwords (429)
    ONE_TIME_PASSWORD_EXPIRED        - : the right one-time password, too late; a «مدیر» resets it again (401)
    NO_USERS_YET                     - : a login before the first user was made (409)
    PASSWORD_CHANGE_REQUIRED         - : a one-time password opens nothing but the change of password (403)
    ROLE_NOT_ALLOWED                 role: the user's role may not do this (403)
    CSRF_FAILED                      - : a write that did not come from this app's own screens (403)
    SCREENS_OUTDATED                 - : a write from a tab opened before the update that changed the units of materials;
                                     its numbers may be in the old unit, so it has to be reloaded (409)
    HOST_NOT_ALLOWED                 - : the app was reached at an address it does not serve ($REBEL_PUBLIC_URL) (403)
    USERNAME_TAKEN                   - (field username)
    USERNAME_INVALID                 - (field username): 3 to 32 Latin letters, digits, dot, dash or underscore
    MOBILE_INVALID                   - (field mobile): not an Iranian mobile number (09xxxxxxxxx)
    PASSWORD_WEAK                    min_length, reason (short | long | common) (field new_password)
    PASSWORD_UNCHANGED               - (field new_password): the new password is the old one
    CURRENT_PASSWORD_WRONG           - (field current_password)
    LAST_MANAGER                     - : the last active «مدیر» cannot be deactivated or lose the role

    The five class defaults (APP_ERROR, NOT_FOUND, VALIDATION_FAILED,
    CONFLICT, INSUFFICIENT_STOCK) carry no details, except INSUFFICIENT_STOCK:
    item_name, needed, available.
    """

    # Class defaults
    APP_ERROR = "APP_ERROR"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    CONFLICT = "CONFLICT"
    INSUFFICIENT_STOCK = "INSUFFICIENT_STOCK"

    # Paid date / settlement shared
    MONTH_ALREADY_SETTLED = "MONTH_ALREADY_SETTLED"
    ORDER_NOT_PAID = "ORDER_NOT_PAID"
    ORDER_ALREADY_SETTLED = "ORDER_ALREADY_SETTLED"
    DATE_IN_FUTURE = "DATE_IN_FUTURE"

    # Payment methods
    PAYMENT_METHOD_INACTIVE = "PAYMENT_METHOD_INACTIVE"
    PAYMENT_METHOD_REQUIRED = "PAYMENT_METHOD_REQUIRED"
    PAYMENT_METHOD_NOT_FOUND = "PAYMENT_METHOD_NOT_FOUND"
    PAYMENT_METHOD_RULE_PENDING = "PAYMENT_METHOD_RULE_PENDING"
    PAYMENT_METHOD_DUPLICATE_NAME = "PAYMENT_METHOD_DUPLICATE_NAME"

    # Settlements
    SETTLEMENT_MONTH_NOT_ENDED = "SETTLEMENT_MONTH_NOT_ENDED"
    SETTLEMENT_NOTHING_PENDING = "SETTLEMENT_NOTHING_PENDING"
    SETTLEMENT_RACED = "SETTLEMENT_RACED"
    SETTLEMENT_CONFLICT = "SETTLEMENT_CONFLICT"
    SETTLEMENT_DATE_BEFORE_MONTH_END = "SETTLEMENT_DATE_BEFORE_MONTH_END"
    SETTLEMENT_DATE_BEFORE_PAID = "SETTLEMENT_DATE_BEFORE_PAID"
    SETTLEMENT_WHOLE_MONTHS_ONLY = "SETTLEMENT_WHOLE_MONTHS_ONLY"
    SETTLEMENT_ORDER_WRONG_METHOD = "SETTLEMENT_ORDER_WRONG_METHOD"
    SETTLEMENT_NOT_MONTHLY = "SETTLEMENT_NOT_MONTHLY"

    # Partners, shares and closings
    PERIOD_CLOSED = "PERIOD_CLOSED"
    SHARE_SUM = "SHARE_SUM"
    SHARE_MONTH_PAST = "SHARE_MONTH_PAST"
    SHARE_SET_NOT_DELETABLE = "SHARE_SET_NOT_DELETABLE"
    PARTNER_HAS_SHARE = "PARTNER_HAS_SHARE"
    PARTNER_MOVEMENT_FROM_PAYOUT = "PARTNER_MOVEMENT_FROM_PAYOUT"
    CLOSING_NOT_AFTER_LAST = "CLOSING_NOT_AFTER_LAST"
    CLOSING_NOT_LATEST = "CLOSING_NOT_LATEST"
    CLOSING_ALREADY_REOPENED = "CLOSING_ALREADY_REOPENED"
    BANK_MONTH_NOT_ENDED = "BANK_MONTH_NOT_ENDED"

    # Loans
    EXPENSE_FROM_LOAN = "EXPENSE_FROM_LOAN"
    LOAN_HAS_PAYMENTS = "LOAN_HAS_PAYMENTS"
    LOAN_PRINCIPAL_EXCEEDED = "LOAN_PRINCIPAL_EXCEEDED"
    LOAN_PAYMENT_BEFORE_RECEIVED = "LOAN_PAYMENT_BEFORE_RECEIVED"

    # Categories
    CATEGORY_IN_USE = "CATEGORY_IN_USE"
    CATEGORY_HAS_SUBCATEGORIES = "CATEGORY_HAS_SUBCATEGORIES"
    CATEGORY_PARENT_INACTIVE = "CATEGORY_PARENT_INACTIVE"
    CATEGORY_DUPLICATE_NAME = "CATEGORY_DUPLICATE_NAME"

    # Products / suppliers
    PRODUCT_NO_RECIPE = "PRODUCT_NO_RECIPE"
    PRODUCT_NO_UNIT_COST = "PRODUCT_NO_UNIT_COST"
    COST_ALREADY_SET = "COST_ALREADY_SET"
    COST_CHANGED = "COST_CHANGED"
    MATERIAL_NO_UNIT_COST = "MATERIAL_NO_UNIT_COST"
    SUPPLIER_NOT_FOUND = "SUPPLIER_NOT_FOUND"

    # Names
    NAME_DUPLICATE = "NAME_DUPLICATE"

    # Limits and input shape
    AMOUNT_TOO_LARGE = "AMOUNT_TOO_LARGE"
    QUANTITY_NOT_WHOLE = "QUANTITY_NOT_WHOLE"
    QUANTITY_OUT_OF_RANGE = "QUANTITY_OUT_OF_RANGE"
    PAID_DATE_NOT_ALLOWED = "PAID_DATE_NOT_ALLOWED"

    # Packaging kits
    PACKAGING_KIT_NOT_FOUND = "PACKAGING_KIT_NOT_FOUND"
    PACKAGING_KIT_INACTIVE = "PACKAGING_KIT_INACTIVE"

    # Orders of the web shop
    SAZITO_ORDER_CHANGED = "SAZITO_ORDER_CHANGED"
    SAZITO_ORDER_WRONG_STATE = "SAZITO_ORDER_WRONG_STATE"
    SAZITO_ORDER_BLOCKED = "SAZITO_ORDER_BLOCKED"
    SAZITO_LINK_REFUSED = "SAZITO_LINK_REFUSED"
    SAZITO_NOT_CONNECTED = "SAZITO_NOT_CONNECTED"
    SAZITO_PULL_TOO_SOON = "SAZITO_PULL_TOO_SOON"

    # Stocktake
    STOCKTAKE_STALE = "STOCKTAKE_STALE"

    # Voided orders and corrections
    ORDER_ALREADY_VOIDED = "ORDER_ALREADY_VOIDED"
    ORDER_HAS_RETURN = "ORDER_HAS_RETURN"
    ORDER_NOT_COMMITTED = "ORDER_NOT_COMMITTED"
    STOCKTAKE_AFTER_SALE = "STOCKTAKE_AFTER_SALE"
    VOID_REASON_REQUIRED = "VOID_REASON_REQUIRED"
    ORDER_BULK_NOT_ELIGIBLE = "ORDER_BULK_NOT_ELIGIBLE"
    ORDER_EDIT_NOT_ALLOWED = "ORDER_EDIT_NOT_ALLOWED"
    ORDER_DUPLICATE_ITEM = "ORDER_DUPLICATE_ITEM"
    RECIPE_CHANGED_SINCE_SALE = "RECIPE_CHANGED_SINCE_SALE"
    PRODUCT_INACTIVE = "PRODUCT_INACTIVE"
    ORDER_RETURN_NOT_ALLOWED = "ORDER_RETURN_NOT_ALLOWED"

    # Supplier payables
    SUPPLIER_REQUIRED_FOR_CREDIT = "SUPPLIER_REQUIRED_FOR_CREDIT"
    SUPPLIER_PAYMENT_EXCEEDS_DUE = "SUPPLIER_PAYMENT_EXCEEDS_DUE"
    SUPPLIER_PAYMENT_EXCEEDS_BALANCE = "SUPPLIER_PAYMENT_EXCEEDS_BALANCE"
    SUPPLIER_PAYMENT_SUPPLIER_MISMATCH = "SUPPLIER_PAYMENT_SUPPLIER_MISMATCH"
    SUPPLIER_PAYMENT_ALLOCATION_MISMATCH = "SUPPLIER_PAYMENT_ALLOCATION_MISMATCH"
    SUPPLIER_PAYMENT_BEFORE_PURCHASE = "SUPPLIER_PAYMENT_BEFORE_PURCHASE"
    SUPPLIER_PAYMENT_NOT_FOUND = "SUPPLIER_PAYMENT_NOT_FOUND"
    PURCHASE_NOT_FOUND = "PURCHASE_NOT_FOUND"

    # Purchase invoices
    PURCHASE_DUPLICATE_ITEM = "PURCHASE_DUPLICATE_ITEM"
    SERVICE_PURCHASE_NEEDS_TOTAL = "SERVICE_PURCHASE_NEEDS_TOTAL"

    # Cancelled and corrected purchases
    PURCHASE_ALREADY_CANCELLED = "PURCHASE_ALREADY_CANCELLED"
    PURCHASE_HAS_PAYMENTS = "PURCHASE_HAS_PAYMENTS"
    PURCHASE_STOCK_USED = "PURCHASE_STOCK_USED"
    STOCKTAKE_AFTER_PURCHASE = "STOCKTAKE_AFTER_PURCHASE"
    STOCKTAKE_AFTER_WASTE = "STOCKTAKE_AFTER_WASTE"
    PURCHASE_COST_CHANGED_SINCE = "PURCHASE_COST_CHANGED_SINCE"
    PURCHASE_COST_HISTORY_UNKNOWN = "PURCHASE_COST_HISTORY_UNKNOWN"
    PURCHASE_CORRECTION_BELOW_PAID = "PURCHASE_CORRECTION_BELOW_PAID"

    # Consignment
    CONSIGNEE_INACTIVE = "CONSIGNEE_INACTIVE"
    CONSIGNMENT_DUPLICATE_ITEM = "CONSIGNMENT_DUPLICATE_ITEM"
    CONSIGNMENT_ALREADY_CANCELLED = "CONSIGNMENT_ALREADY_CANCELLED"
    CONSIGNMENT_HAS_ACTIVITY = "CONSIGNMENT_HAS_ACTIVITY"
    STOCKTAKE_AFTER_HANDOVER = "STOCKTAKE_AFTER_HANDOVER"
    CONSIGNMENT_LINE_MISMATCH = "CONSIGNMENT_LINE_MISMATCH"
    CONSIGNMENT_QUANTITY_EXCEEDS_OUT = "CONSIGNMENT_QUANTITY_EXCEEDS_OUT"
    CONSIGNMENT_DATE_BEFORE_HANDOVER = "CONSIGNMENT_DATE_BEFORE_HANDOVER"
    CONSIGNMENT_ORDER_LOCKED = "CONSIGNMENT_ORDER_LOCKED"
    CONSIGNMENT_SALE_HAS_PAYMENTS = "CONSIGNMENT_SALE_HAS_PAYMENTS"
    CONSIGNEE_PAYMENT_EXCEEDS_BALANCE = "CONSIGNEE_PAYMENT_EXCEEDS_BALANCE"
    CONSIGNEE_PAYMENT_EXCEEDS_DUE = "CONSIGNEE_PAYMENT_EXCEEDS_DUE"
    CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH = "CONSIGNEE_PAYMENT_ALLOCATION_MISMATCH"
    CONSIGNEE_PAYMENT_ORDER_MISMATCH = "CONSIGNEE_PAYMENT_ORDER_MISMATCH"
    CONSIGNEE_PAYMENT_BEFORE_SALE = "CONSIGNEE_PAYMENT_BEFORE_SALE"

    # Orders waiting for materials
    ORDER_NOT_SHORT = "ORDER_NOT_SHORT"
    ORDER_AWAITING_MATERIALS = "ORDER_AWAITING_MATERIALS"
    ORDER_NOT_AWAITING = "ORDER_NOT_AWAITING"
    FULFIL_STOCK_SHORT = "FULFIL_STOCK_SHORT"
    FULFIL_DATE_BEFORE_ORDER = "FULFIL_DATE_BEFORE_ORDER"
    STOCK_WANTED_BY_WAITING = "STOCK_WANTED_BY_WAITING"

    # Discounts
    ORDER_DISCOUNT_TOO_LARGE = "ORDER_DISCOUNT_TOO_LARGE"
    DISCOUNT_REASON_NOT_FOUND = "DISCOUNT_REASON_NOT_FOUND"
    DISCOUNT_REASON_INACTIVE = "DISCOUNT_REASON_INACTIVE"

    # Backups
    BACKUP_FAILED = "BACKUP_FAILED"

    # Users and login
    AUTH_REQUIRED = "AUTH_REQUIRED"
    LOGIN_FAILED = "LOGIN_FAILED"
    LOGIN_LOCKED = "LOGIN_LOCKED"
    ONE_TIME_PASSWORD_EXPIRED = "ONE_TIME_PASSWORD_EXPIRED"
    NO_USERS_YET = "NO_USERS_YET"
    PASSWORD_CHANGE_REQUIRED = "PASSWORD_CHANGE_REQUIRED"
    ROLE_NOT_ALLOWED = "ROLE_NOT_ALLOWED"
    CSRF_FAILED = "CSRF_FAILED"
    SCREENS_OUTDATED = "SCREENS_OUTDATED"
    HOST_NOT_ALLOWED = "HOST_NOT_ALLOWED"
    USERNAME_TAKEN = "USERNAME_TAKEN"
    USERNAME_INVALID = "USERNAME_INVALID"
    MOBILE_INVALID = "MOBILE_INVALID"
    PASSWORD_WEAK = "PASSWORD_WEAK"
    PASSWORD_UNCHANGED = "PASSWORD_UNCHANGED"
    CURRENT_PASSWORD_WRONG = "CURRENT_PASSWORD_WRONG"
    LAST_MANAGER = "LAST_MANAGER"


DEFAULT_CODES = frozenset({
    ErrorCode.APP_ERROR,
    ErrorCode.NOT_FOUND,
    ErrorCode.VALIDATION_FAILED,
    ErrorCode.CONFLICT,
    ErrorCode.INSUFFICIENT_STOCK,
})


class AppError(ValueError):
    """Base class for all application errors raised by db/."""

    default_code = ErrorCode.APP_ERROR

    def __init__(self, message: str, *, code: ErrorCode | None = None, details: dict | None = None):
        super().__init__(message)
        self.code = code or self.default_code
        self.details = dict(details or {})


class NotFoundError(AppError):
    """A referenced record does not exist."""

    default_code = ErrorCode.NOT_FOUND


class ValidationError(AppError):
    """Bad input."""

    default_code = ErrorCode.VALIDATION_FAILED

    def __init__(
        self,
        message: str,
        field: str | None = None,
        *,
        code: ErrorCode | None = None,
        details: dict | None = None,
    ):
        super().__init__(message, code=code, details=details)
        self.field = field


class InsufficientStockError(ValidationError):
    """Not enough stock to satisfy a requested quantity."""

    default_code = ErrorCode.INSUFFICIENT_STOCK

    def __init__(self, message: str, item_name: str, needed, available):
        super().__init__(
            message,
            details={"item_name": item_name, "needed": needed, "available": available},
        )
        self.item_name = item_name
        self.needed = needed
        self.available = available


class ConflictError(AppError):
    """Duplicates, or an invalid state transition (e.g. returning an already-refunded order)."""

    default_code = ErrorCode.CONFLICT


class BackupError(AppError):
    """A database backup could not be made (a server-side failure, not bad input: the API answers 500 with the
    usual envelope). `reason` is one of disk_full, locked, integrity, folder, unknown."""

    default_code = ErrorCode.BACKUP_FAILED

    def __init__(self, message: str, reason: str = "unknown"):
        super().__init__(message, details={"reason": reason})
        self.reason = reason


class LoginError(AppError):
    """Not logged in, or the login was refused (HTTP 401)."""

    default_code = ErrorCode.AUTH_REQUIRED


class NotAllowedError(AppError):
    """Logged in or not, this request is not allowed (HTTP 403)."""

    default_code = ErrorCode.ROLE_NOT_ALLOWED


class LoginLockedError(AppError):
    """Too many wrong passwords (HTTP 429, with Retry-After)."""

    default_code = ErrorCode.LOGIN_LOCKED
