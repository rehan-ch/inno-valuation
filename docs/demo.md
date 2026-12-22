# Demo walk-through

A 15 minute tour of Version 1 on the local stack with the demo company.

## Before the demo

```bash
bin/dev                 # API :8000, worker, web :3000 (leave it running)
bin/seed-demo --reset   # a fresh Northwind Outfitters; prints the accounts (needs ENVIRONMENT=development in .env)
```

Open http://localhost:3000/sign-in. Every demo account uses the password the seed prints.

| Person | Role | Use it to show |
|---|---|---|
| dana.northwind@innovaluation.enterprises | Owner | Everything: dashboard, targets, importance, activity log |
| priya.northwind@innovaluation.enterprises | Member | A member's view; she owns "Gear rental subscription" |
| ines.northwind@innovaluation.enterprises | Investor | Read-only: sees results, cannot answer or add ideas |
| amy.consultant@innovaluation.enterprises | Consultant | Amy's view: final results and confirmed ideas only |

Things to know before you start:
- There is no AI key yet, and without one in `.env` everything that needs the AI is hidden: the Ideas pages, the idea side of the dashboard, targets, history and dimension pages, "What does this mean?" on readiness questions, and AI advice. Steps marked "needs the AI key" below cannot be shown until the key arrives; the rest of the tour works as written.
- The demo ideas are in the database all the same: the seed scores them with sample proposals (every dimension at the middle of the scale) and the owner's review, which is the real flow, so they have realistic scores the moment a key is set.
- Signing in more than 30 times in 15 minutes from one machine locks sign-in for that machine. `bin/seed-demo` clears the lock.
- Four things on screen are working defaults that Amy has not confirmed yet, so present them as open, not as her rule: the priorities list shows the lowest five; dimension importance only orders priorities whose scores tie; a target is set per dimension, and an idea target applies to every idea; "strengths" are our own display choice (up to three dimensions above every priority).
- A browser extension can make the development overlay show "1 issue" (a hydration notice). It is not from the app.

## The tour

1. **Dashboard** (sign in as Dana). Innovation Readiness 194 out of 300, "Building Blocks", in the book's words. With the AI key, the Innovation Quotient of one idea out of 100 with its Value for Money sits beside it, never combined; pick another idea in the card to change the right-hand score only.
2. **Compass.** Below the cards: 12 segments in the book's order, grouped into the three categories with category scores. Hover or tab through the segments; the table beside it holds the same numbers. Dashed marks are targets. With the AI key, switch between "Readiness" and "Idea IQ": the idea compass is coloured by the book's three levels.
3. **Priorities.** The five lowest dimensions with the book's next steps, for readiness and, with the AI key, separately for the idea.
4. **A dimension.** Click "Sustainable Future" (the top readiness priority). The page shows the book's description and next steps, the team's agreed answer to each of its five questions, the target and gap, and how the score moved since the first assessment; with the AI key, also the idea's score with the AI's reasons and the owner's note.
5. **Targets** (top navigation). Set a readiness target for Brand Magnetism, save, and the gap appears. Earlier targets stay in the list below. A target never changes a score.
6. **History.** Readiness went from 165 (Emerging Innovator) to 194 (Building Blocks) in two months, with the change per dimension. Open an earlier result from the column heading to see it as it was, and export the table as CSV. With the AI key, the ideas are below: "Gear rental subscription" was scored twice, IQ 58.3, then 65.8 after the pilot.
7. **Readiness, start to finish** (optional, about 5 minutes). Readiness, "Start a readiness assessment"; answer as Dana, sign in as Priya and answer, then back as Dana: start agreeing, set the agreed answers, finalise. The result page has the compass, priorities and strengths.
8. **PDF report.** On a readiness result, "Make a PDF report". It is ready in a few seconds: download it, and the "report is ready" email is in Mailpit (http://localhost:8025). Every number in it is the number on the page. Asking again with nothing changed gives the same version.
9. **Score an idea** (needs the AI key). Ideas, "Repair and resale counter", Review. The AI's proposal is waiting: change a few scores, add a note, confirm. The result page shows the IQ, Value for Money, the compass, strengths and priorities. The scores cannot change afterwards; "Score again" makes a new assessment and keeps this one.
10. **Compare ideas** (needs the AI key). In the ideas list tick two scored ideas and compare them side by side.
11. **Dimension importance.** Organisation, "Set dimension importance". It only decides the order of priorities whose scores tie; it never changes a score or the IQ.
12. **Activity log.** Organisation, "Open the activity log": who did what and when, with the method version and the AI model. Filter by action or person, export as CSV. Nothing in it can be edited.
13. **Other roles.** Sign in as Ines (investor) to show a read-only member, and as Amy (consultant) to show that she sees final results (and, with the AI key, confirmed ideas) only, and neither the team nor the activity log. Amy first picks Northwind Outfitters in the organisation switcher at the top right.

## Not in this tour

- The platform admin panel (`/admin`) is for platform staff only and answers "not found" to everyone else, the demo owner included. A platform admin has no organisation, so none of the demo company's members can be one. To see it locally, sign up with a new address, confirm it from the email in Mailpit (http://localhost:8025), run `uv run python -m app.platform_admins grant <that address>` in `backend/` and sign in.
- AI advice is built but hidden until the server has an AI key. With a key: open a readiness result or an idea's confirmed scores, "Get AI advice", and after about a minute the page shows what the result means, a consultation suggestion, recommendations for the priorities (the method's next steps as written, beside the AI's advice) and actions to close the gaps; each dimension page shows its own part, and a PDF report made afterwards carries it.
- Not built: the AI's questions about the company before scoring (waits for Amy's answer on sending company details to the AI provider, and the AI key).
- Not live yet: the app runs on this machine only until hosting is set up.
