# How to fill in the answer key

You are writing the "right answers" we will mark our AI against. They have to be your own, so please
**don't run MarketTwin or ask an AI** about these four launches first.

For each launch, read its file in this folder (for example `plant-box.json`). Then fill in its row in
`answer-key.csv`, which opens in Excel. Allow about 20 minutes each.

| Column | What to write |
|---|---|
| `status` | `Proceed`, `Test First` or `Don't Proceed` |
| `market` | The market you would choose, spelled as in the file. Leave blank for `Don't Proceed` |
| `test_first` | The number you would check before spending the budget, from the list below. If two are equally good answers, separate them with `;` |
| `flip_low`, `flip_high` | Roughly where that number turns a profit into a loss. Leave both blank if you are not sure |
| `your_reasons` | A sentence or two, so we can discuss disagreements |

What each status means:

- **Proceed:** it still makes money if any one number turns out badly.
- **Test First:** one uncertain number could turn a profit into a loss (or a loss into a profit), and
  a test costing under 30% of the budget would tell you.
- **Don't Proceed:** it loses money and no affordable test would change that.

Numbers you can name in `test_first`:

| Write this | Meaning |
|---|---|
| `variable_cost` | What one customer costs you each month |
| `cac` | What it costs to win one paying customer |
| `lifetime_months` | How many months a customer keeps paying |
| `fixed_cost` | Set-up, licences and legal costs |
| `price_sensitivity` | How much harder it gets to win customers when the price goes up |

To check whether a launch makes money:

```
customers = (budget - fixed cost) / cost to win one customer
profit    = customers x (price - monthly cost) x months they stay - budget
```

Watch for sources that are old, biased, measured in a different situation or missing a cost. If
something in a file is unclear, note it in `your_reasons` rather than asking whoever wrote it.
