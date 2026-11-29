# Source card

One card per source, kept in the owner's own folder next to their monitors (for example `cards/<site>.md`). Never commit cards to this plugin. They reveal what the owner collects.

The next agent reads the card before touching the source. Update it after every repair.

```markdown
# <site> / <what is collected>

- URL: <the page or endpoint that carries the records>
- Rung that works: <plain | headers | tls | browser | headed | proxy> (since <date>)
- Anti-bot seen: <vendor and markers, or none>
- Records live in: <xhr:<call> | next_data path | window:<name> | assign:<name> | jsonld | sitemap>
- Fields: id=<path>, name=<path>, price=<path and why this price>, url=<path or template>
- Verified: <date>, <n>/<m> rendered prices matched (evidence <run>/<attempt id>)
- Traps: <cents, installment vs cash price, flash-sale field, lazy grid, deeper URL more protected than home>
- Blocked routes: <what failed and the evidence ids>
- Repairs: <date, what broke, what changed>
```
