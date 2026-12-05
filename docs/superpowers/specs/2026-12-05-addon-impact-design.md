# Add-on uninstall impact analysis

DXC Sage reports recorded SAINT eligibility and evidence of potential impact. It reads SAP through RFC_READ_TABLE and produces an analysis of the named components. The existing workflow key remains `sap_addon_uninstall_guide`. A call without component names lists eligibility. A detailed call can assess up to ten named components. Saved AI classifications are used in the risk assessment.

## Adding a check

Add one public `check_<name>.py` file under `sage_api/src/sage/sap/impact/` for each independent check. The workflow discovers and imports these modules in ascending filename order. Keep imports free of SAP calls and other side effects. Each module exports the following:

| Export | Contract |
| --- | --- |
| `NAME` | Unique, stable identifier for the check |
| `TITLE` | Human-readable heading for reports and chat |
| `HEADERS` | Ordered sequence of column labels for the detail rows |
| `TABLES` | SAP table names the check needs to read |
| `TASKS` | Read-only task classes used by the check, including shared `ReadTable` when used |
| `async run(ctx, components)` | Return a mapping from each input component name to its `Impact` |

`Component` and `Impact` are defined in `sage.sap.impact.base`. Each component has a `name`, its repository `objects` as ordered `(type, name)` pairs, its `packages`, and `objects_complete`. The flag is false when the package or object inventory hits the RFC row cap. An incomplete object inventory can support positive findings. A check whose absence conclusion depends on complete input should return `not_checked` with the reason unless it can establish coverage independently.

`Impact` has `status` (`found`, `none`, or `not_checked`), a short `summary`, the `total` count before sampling, `rows` in header order, `truncated`, and a `reason` for any coverage gap. Keep evidence rows deterministic and sample the first 50. The result model enforces the per-check, per-component cap and marks omitted rows as truncated. Set `truncated` when the SAP read was incomplete, even if the sample has fewer than 50 rows, and explain whether the count is a minimum. Use `none` for a completed search with zero matches. Use `not_checked` when the check cannot establish a result.

Use `await ctx.task(TaskClass, input)` for every SAP read. The shared async helper `read_all(ctx, table, fields, key, values, size, where="")` batches an equality filter, splits truncated batches, and returns the rows plus the keys still cut when read individually. Pass keys in a stable order and use trusted column and table names. Make task calls sequentially, including within a check. Branch on component input and recorded task results so replay follows the same sequence.

The workflow collects declared tasks and table requirements. Check-specific tables are optional in workflow health. A stored probe records whether the RFC user can read each declared table, once per table per call. A failed probe or a read error records the affected check as `not_checked`. The remaining checks continue. Eligibility and inventory still use their existing core table requirements. Completed results embed each check's title, headers, and data so Excel, chat, and Markdown export render the same findings even if the check module later changes. Older stored results open with their original facts and tables.

## Testing a check

Keep the fixture in the check's test file. Pass `Component` values directly to `await check.run(ctx, components)`. Supply a local context with an async `task(self, task_cls, data)` that records the input and returns the task's real output model from test rows. This exercises the actual filters, batching, and transformations without changing shared test fakes or requiring a SAP system. Use local fixture cases for matches, no matches, incomplete inventory, and truncated reads as applicable. For workflow integration, declare dummy modules, patch discovery or the workflow's check tuple, and patch only the test's RFC probe or read method to simulate denied access.

From `sage_api`, run `uv run pytest tests/test_addon_impact.py -q` for the discovery, replay, and rendering contract. Run the new check's test file with the same command pattern.
