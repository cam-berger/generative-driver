# 11. What leaves an effect uncertain

Status: Accepted, 2026-11-19.

The configurator must never repeat a write or an actuation whose outcome it does not know. The rule that decides when an effect is uncertain was written twice: in the worker gateway, and in the device access that serves generated tools and managed sessions. The two copies disagreed. Between them they stopped the operator for effects that could not have happened: a read over a channel that resets on open, a write that failed before its command was sent, a run granted `write` after any restart, and a cleanup that failed. The owner decided:

1. Only a write or an actuation can leave an uncertain effect. A reset needs its effect grant and nothing more.
2. An effect stays uncertain only when the requested command may have been sent and its execution did not succeed.
3. A restart marks a run uncertain only for a recorded pending effect: the stored mark of one write or actuation whose outcome is not known.
4. The operator resolves an uncertain effect of a run with the same statement as for a managed session: `effect_resolution` `confirmed_safe`, and an observation with a `source`, a `message` and `prior_execution_stopped` true.
5. A cancellation keeps no successful write uncertain. A call that ended without a result stays uncertain.
6. Trust a refusal, then check it (added by the owner's decisions of 2026-12-31 and 2027-01-01). A write that the device refuses leaves no uncertain effect when the configurator's own readings show that nothing changed. All of this must hold:
   - The operation is a `write`, and the device answers its first exchange with a reply that the model declares as a rejection. A later refusal leaves what the exchanges before it did.
   - The behaviour table says what the request would have changed. The operation's rows are valid, every `accepts` row lists an effect and no `rejects` row does. The `accepts` rows for this request are stated for its arguments, apart from those that their effects take. These are the rows whose input tests the request meets or, when it meets none, any row stated for its arguments.
   - Every state that the operation's rows list as an effect is read before the request and again after the refusal, and reads the same.

   Otherwise the effect stays uncertain, and the result says why under `rejection`. Where the device now shows what an `accepts` row lists and did not show it before, it carried out what it said it refused. That is a difference from the model and starts a repair.

   The device may have shown what an `accepts` row lists before the request already, as a device that runs does when it refuses to start. The effect is settled all the same. But the readings would be no different had the device carried the request out, so a `rejects` row that the call named gets no mark.

   A refused request is not sent again in its stage while nothing has changed, since a refusal is no reason to retry. It may be sent again once the device accepted a write or an actuation, once an uncertain effect was resolved, and to another device.

The rule is written once: one function reads a tool's result, one class checks a refusal, and one module records every dispatch and owns the uncertain effects. A failed cleanup is recorded as an event and marks nothing.

Why: the operator is stopped only when a write or an actuation may really have gone out. Nothing is cleared silently: a call that ended without a result, a result that does not say whether the command was sent, and a flag an earlier version set all stay until the operator's statement. Only the verified replacement of a supplied device resolves a pending effect without one.

Why decision 6: a refusal is an answer, yet one plain refusal stopped a run on a physical device until the operator's statement. The next write needs to know that the refused request is over and what state the device is in. The rejection says the first, and the readings say the second. The model is under test, so its word is not enough: a model that calls the acceptance a refusal would clear a write that happened. The reading before the request settles two cases that a reading after it cannot. A device that already held the requested state looks as if it had carried the request out. A device that stores another value, such as the nearest it allows, and answers with an error looks as if nothing had changed. The owner was shown two other ways: keep decision 2 as it was, or trust a declared rejection without a check ([run-faults ticket 11](../../.scratch/resolved.md#run-faults-ticket-11)).

A refused actuation stays uncertain as before, since it may have moved something that no read shows. So does a write that the device ignores or answers with what the model does not declare: the device may still be at work on the request, so an unchanged reading settles nothing.

The cost of decision 6: a reading of each of these states before every write, also before one that the device accepts. The check is as good as the table. It misses a change that no row lists, that no read reports or that comes only later, as decision 2 does for a write that the device accepts. A package holds no table, so a managed session and `serve` still stop at a refusal.

The cost: a write the configurator could not start, because the checked copy of the package was refused or could not be read back, still stays uncertain, although nothing reached the device.
