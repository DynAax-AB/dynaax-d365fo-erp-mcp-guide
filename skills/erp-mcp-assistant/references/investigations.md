# Investigations: why is it stuck?

Playbooks for the questions consultants and key users ask most: why a
sales order won't invoice, why a general journal won't post, and why a
batch job "ended" without doing its work. Each one is a list of checks to
read through the ERP MCP server, in order, with what each finding means.

Investigations only read. Never post, invoice, run a job or click a
button to see what happens.

## 1. Evidence labels

Label every finding with one of these. Put the label in the report, not
just in your head.

| Label | Means | Example |
|---|---|---|
| **Observed** | A tool returned it in this session | `OnHoldStatus` of US-004 is `All` |
| **Inferred** | It follows from what you observed | A customer on hold for All can't be invoiced |
| **Hypothesis** | It could explain the problem, but you have no evidence for it yet | The batch job's query may filter on a date range |
| **Unknown** | You couldn't check it, and why | The posting log isn't exposed through MCP |

Rules:

- A check you couldn't make is **Unknown**, never "passed" or "fine".
- One observation can rule a hypothesis in or out. Say which.
- Several problems can be true at once. Report each one; don't stop at the
  first and call it "the cause" if the rest weren't checked.
- Zero rows is evidence only after the company check (section 9 of
  `safe-patterns.md`). Otherwise it is Unknown: it may be access or the
  wrong company.
- Never upgrade a hypothesis to a cause because it's the usual one.

## 2. Investigation report

```text
<The answer in one to three sentences: the most likely cause, or "I can't
tell yet" and the single most useful next check.>

**What I found**
- Observed: <finding> (<entity or form>, <filter>)
- Inferred: <what follows from it>
- Hypothesis: <possible cause you couldn't confirm>
- Unknown: <what you couldn't check, and why>

**What I didn't do**
- Nothing was changed, posted or run.

**Next steps**
- <who does what: for example "an AR clerk releases the hold in the F&O client">
```

For a simple case with one clear cause, keep it to the answer and three
or four lines. Use the full report when there are several findings or
unknowns.

If the user wants a fix made, that's a new request: the change pattern,
with its own write confirmation and yes, and only where writes are on.

## 3. Playbook: a sales order won't invoice

Need: the sales order number and the company. Ask for the error text if
the user tried to invoice and got one.

| # | Check | Read | Means |
|---|---|---|---|
| S1 | The order exists in this company, and its status | `SalesOrderHeadersV2`: `SalesOrderNumber`, `SalesOrderStatus`, `OrderingCustomerAccountNumber`, `InvoiceCustomerAccountNumber`, `dataAreaId` | `Invoiced`: already done, see S2. `Canceled`: can't be invoiced. `Backorder`: nothing delivered yet, see S5 |
| S2 | Was it invoiced already? | `SalesInvoiceHeadersV2` (read-only), filter `SalesOrderNumber` and `dataAreaId`: `InvoiceNumber`, `InvoiceDate` | An invoice row means it was invoiced, perhaps partly |
| S3 | Is the invoice account on hold? | `CustomersV3` for `InvoiceCustomerAccountNumber` (and the ordering account if different): `OnHoldStatus` | `Invoice` or `All` blocks invoicing. This is a very common cause |
| S4 | The lines | `SalesOrderLines`, filter `SalesOrderNumber`: `LineNumber`, `ItemNumber`, `OrderedSalesQuantity`, `SalesOrderLineStatus`, `IsLineStopped` | A stopped line isn't invoiced. Find the delivered and remaining quantity fields in `data_get_entity_metadata`; don't guess their names |
| S5 | Has anything been delivered? | Line status from S4; the packing slip, if an entity for it turns up with `data_find_entity_type` ("sales packing slip") | If invoicing works from packing slip quantity, nothing delivered means nothing to invoice |
| S6 | Is the posting date's period open for receivables? | `LedgerFiscalPeriodsV2` for the company's ledger: `PeriodName`, `PeriodStatus`, `CustAccessLevel`. Find the period's date fields in the metadata | A period that isn't open, or closed for receivables, stops posting |
| S7 | Credit management hold | Not in the entities above. Try `data_find_entity_type` ("credit management", "credit hold") | Credit management holds are separate from `OnHoldStatus`. Unknown if you can't find it |

Usually Unknown through MCP: the posting profile, financial dimension
validation, and the text of the error from the posting attempt. Ask the
user for the error text; the `posting-error-explainer` skill, if they
have it, explains it.

Common false conclusions:

- "The order is open, so that's the problem." `Backorder` is the normal
  status before delivery.
- "The customer is over their credit limit, so it's blocked." Only if
  credit management is set up to block; check S7.
- "No invoice found" before the company check.

## 4. Playbook: a general journal won't post

Need: the journal batch number and the company. Ask for the error text if
there is one.

| # | Check | Read | Means |
|---|---|---|---|
| J1 | The journal and whether it's posted | `LedgerJournalHeaders`: `JournalBatchNumber`, `JournalName`, `IsPosted`, `JournalTotalDebit`, `JournalTotalCredit` | `IsPosted` Yes: nothing to post |
| J2 | Does each voucher balance? | `LedgerJournalLines`, filter `JournalBatchNumber`: `Voucher`, `TransDate`, `AccountDisplayValue`, `OffsetAccountDisplayValue`, `DebitAmount`, `CreditAmount`, `CurrencyCode` | Sum debit and credit per voucher and currency. A line with an offset account balances itself. An unbalanced voucher won't post |
| J3 | Is the period open on each line's date? | `LedgerFiscalPeriodsV2` for the company's ledger: `PeriodName`, `PeriodStatus`, `LedgerAccessLevel`. Find the date fields in the metadata | On hold or closed: no posting on that date |
| J4 | Approval | The journal name may need workflow approval. Look for an approval field in the header's metadata | Not approved: it can't post yet. Unknown if no field is exposed |
| J5 | Accounts and dimensions | `MainAccounts` for each main account (look for a blocked or suspended field in the metadata) | A suspended account or an invalid dimension combination stops posting |

Usually Unknown through MCP: whether the journal is locked by another
user or a batch, dimension validation rules, and the posting log. Ask the
user for the error text.

Common false conclusions:

- "The header totals match, so it balances." Each voucher must balance,
  per currency.
- Reporting only the first problem. An unbalanced voucher and a period on
  hold are two separate findings; both must be fixed.

## 5. Playbook: a batch job ended, but the work isn't done

Need: the job's description or ID, roughly when it ran, the company, and
which records it should have processed.

| # | Check | Read | Means |
|---|---|---|---|
| B1 | The job's status and run times | Batch jobs aren't exposed as a data entity. Use `form_find_menu_item` ("batch jobs"), open the display item, filter on the description, read the grid, close the form | `Ended` means the job ran to the end, not that it did what you expected. `Error`: a task failed |
| B2 | The business outcome | The records it should have processed, with data tools. For invoice posting: are the orders still `Delivered`, with no row in `SalesInvoiceHeadersV2`? | Ended, with work left over: the outcome is incomplete. Say both |
| B3 | Why those records weren't picked up | Run the relevant playbook on one leftover record (section 3 or 4) | A hold or a closed period explains skipped records better than the job does |

Only read on the batch job form. Never click a button there (run now,
change status, delete): those are writes.

Usually Unknown through MCP: the job's query and parameters, each task's
log and messages, and the user the job runs as. Ask the user for the job's
history and log (an export or a screenshot). The `batch-job-analyzer`
skill, if they have it, works from those files.

Hypotheses to weigh, with evidence for or against each:

- The query's range (dates, customers, status) didn't include the records.
- The job ran in another company than the records.
- The records were created or delivered after the job ran.
- The records failed a prerequisite (hold, period) and were skipped.

Common false conclusions:

- "It ended, so it worked."
- Rerunning the job to see. That posts documents.

<!-- REVIEW: check in a sandbox which of these checks the ERP MCP server can actually make: whether SalesInvoiceHeadersV2 and LedgerFiscalPeriodsV2 are readable through data_find_entities, whether a packing slip entity is exposed, and whether the batch jobs form opens with form_open_menu_item. Note the version checked. -->
