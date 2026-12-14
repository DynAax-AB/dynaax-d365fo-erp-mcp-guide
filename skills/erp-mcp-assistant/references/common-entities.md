# Common entities: where to look first

Standard F&O data entities for the questions users ask most. Use this list
before calling `data_find_entity_type`: each discovery call costs time
and, outside Copilot Studio, Copilot Credits.

Checked on 2026-12-14 against the standard application metadata (models
Foundation, Ledger and Directory). Names are the OData collection names
the data tools use.

This is a shortcut, not a promise:

- Your environment may have newer versions, extensions or no access for
  this user. If an entity here fails or returns an error about its name,
  fall back to `data_find_entity_type`.
- Before any **change**, always call `data_get_entity_metadata`, even for
  an entity on this list. Field names alone aren't enough to write safely.
- Every company-specific entity needs the company check in section 9 of
  `references/safe-patterns.md`.

## Master data

| Question | Collection | Keys | Useful fields | Watch out for |
|---|---|---|---|---|
| A customer, its credit limit or hold status | `CustomersV3` | `dataAreaId`, `CustomerAccount` | `OrganizationName`, `CustomerGroupId`, `CreditLimit`, `OnHoldStatus` | Persons have name fields of their own (`PersonFirstName`, `PersonLastName`); leave them out unless needed |
| A vendor or its hold status | `VendorsV2` | `dataAreaId`, `VendorAccountNumber` | `VendorOrganizationName`, `OnHoldStatus`, `VendorHoldReleaseDate`, `BankAccountId` | `BankAccountId` is the ID of the default bank account, not the number |
| A vendor's bank accounts | `VendorBankAccounts` | `dataAreaId`, `VendorAccountNumber`, `VendorBankAccountId` | `BankName`, `SWIFTCode`, `ActiveDate`, `ExpirationDate` | Don't select `BankAccountNumber` or `IBAN` (section 5 of `safe-patterns.md`); always name the fields. Bank account changes can be under approval workflow: hand changes over to a person |
| A released product | `ReleasedProductsV2` | `dataAreaId`, `ItemNumber` | `SearchName`, `ProductType`, `ProductGroupId`, `ItemModelGroupId` | Changing groups affects costing and posting: hand over |
| A main account | `MainAccounts` | `ChartOfAccounts`, `MainAccountId` | `Name`, `MainAccountType`, `PostingType`, `DefaultCurrency` | Shared across companies through the chart of accounts: no `dataAreaId`. A change hits every company on that chart: hand over |
| The list of companies | `LegalEntities` | `LegalEntityId` | `Name` | Use it to check a company ID the user gave you |

## Documents

| Question | Collection | Keys | Useful fields | Watch out for |
|---|---|---|---|---|
| A sales order | `SalesOrderHeadersV2` | `dataAreaId`, `SalesOrderNumber` | `SalesOrderStatus`, `OrderingCustomerAccountNumber`, `InvoiceCustomerAccountNumber`, `CurrencyCode` | Invoiced or cancelled orders can't be changed |
| Sales order lines | `SalesOrderLines` | `dataAreaId`, `SalesOrderNumber`, `LineNumber` | `ItemNumber`, `OrderedSalesQuantity`, `LineAmount`, `SalesOrderLineStatus`, `IsLineStopped` | The collection has no "V2" in its name, though the entity is the V2 one |
| A purchase order | `PurchaseOrderHeadersV2` | `dataAreaId`, `PurchaseOrderNumber` | `PurchaseOrderStatus`, `DocumentApprovalStatus`, `OrderVendorAccountNumber`, `CurrencyCode` | Check `DocumentApprovalStatus` before any change: a change can send an approved order back through approval |
| Purchase order lines | `PurchaseOrderLinesV2` | `dataAreaId`, `PurchaseOrderNumber`, `LineNumber` | `ItemNumber`, `PurchaseOrderLineStatus`, `IsLineStopped` | Same approval rule as the header |
| A free text invoice | `FreeTextInvoiceHeaders` | `InvoiceIdentifier` (a record ID) | `FreeTextNumber`, `CustomerAccount`, `InvoiceId`, `InvoiceDate`, `DueDate` | Find it by `FreeTextNumber` and `dataAreaId` first. Posting is a write; `InvoiceId` is empty until it's posted |
| A general journal | `LedgerJournalHeaders` | `dataAreaId`, `JournalBatchNumber` | `JournalName`, `Description`, `IsPosted`, `JournalTotalDebit`, `JournalTotalCredit` | Posted journals can't be changed. Posting is a write |
| General journal lines | `LedgerJournalLines` | `dataAreaId`, `JournalBatchNumber`, `LineNumber` | `Voucher`, `TransDate`, `AccountDisplayValue`, `OffsetAccountDisplayValue`, `DebitAmount`, `CreditAmount`, `CurrencyCode` | A line with an offset account balances itself. Check balance per voucher and currency |
| Sales invoices | `SalesInvoiceHeadersV2` | `dataAreaId`, `InvoiceNumber` | `InvoiceDate`, `SalesOrderNumber`, `InvoiceCustomerAccountNumber`, `TotalInvoiceAmount`, `CurrencyCode` | Read-only entity. Filter on `SalesOrderNumber` to see whether an order was invoiced |
| Fiscal period status | `LedgerFiscalPeriodsV2` | Ledger, calendar, year and period (see the metadata) | `LedgerName`, `Calendar`, `YearName`, `PeriodName`, `PeriodStatus`, `LedgerAccessLevel`, `CustAccessLevel`, `VendAccessLevel` | Shared per ledger, not per `dataAreaId`. Find the period's date fields in the metadata |

## Stock

| Question | Collection | Keys | Useful fields | Watch out for |
|---|---|---|---|---|
| On-hand stock per warehouse | `WarehousesOnHandV2` | `dataAreaId`, `ItemNumber`, `InventorySiteId`, `InventoryWarehouseId` (plus product dimensions) | `OnHandQuantity`, `AvailableOnHandQuantity`, `ReservedOnHandQuantity`, `OrderedQuantity` | Read-only entity. One row per item, site, warehouse and product dimension combination: filter on the item first |

## Before a change: status checks

Some records look editable but aren't, or a change starts something else.
Read these fields before you write the confirmation, and put what you find
in it:

| Record | Field to check | What it means |
|---|---|---|
| Purchase order | `DocumentApprovalStatus` | Approved or in review: a change may restart approval |
| Sales or purchase order | `SalesOrderStatus`, `PurchaseOrderStatus` | Invoiced or cancelled: no change |
| Order line | `IsLineStopped` | A stopped line won't be processed further |
| General journal | `IsPosted` | Posted: no change |
| Free text invoice | `InvoiceId` | Filled in: already posted, no change |

<!-- REVIEW: confirm in a sandbox that the data tools accept these collection names as they are (and not the entity or public names), and note the version checked. -->
