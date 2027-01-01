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
7. A worker may have a supplied device replaced (added 2027-01-01, by the owner's decision). While an effect is uncertain, the worker of probe, ground or fresh reuse can ask for a new device with the tool `replace_device`, on a run that may write or actuate. All of this must hold:
   - Each uncertain effect belongs to a finished call of that worker that failed for the model, and none of its calls on the device failed for another reason, such as a fault of the host. Otherwise the effect waits for the operator, as before.
   - The provider of the device confirms that the old device has stopped and that a new one runs in its first state, and the configurator verifies that receipt.
   - The stage has a replacement left. It has three, whether or not each one works. A resumed stage goes on counting, and the same stage after a repair has three of its own.

   The new session and binding, the binding of the worker's assignment and the settled effect are recorded in one transaction. When anything fails, none of it is recorded and the effect stays uncertain. The worker is told that the new device is in its first state, that the uncertain call was not repeated and how many replacements are left. The tool takes no request id: when a worker did not get the answer to a call that worked, nothing is uncertain any more, so a second call replaces nothing and says how many replacements are left. Whoever reads the calls of that stage later sees where the device was replaced. On an operator's binding, in a managed session and under `serve` there is no such tool, and nothing changes.

The rule is written once: one function reads a tool's result, one class checks a refusal, and one module records every dispatch and owns the uncertain effects. A failed cleanup is recorded as an event and marks nothing.

Why: the operator is stopped only when a write or an actuation may really have gone out. Nothing is cleared silently: a call that ended without a result, a result that does not say whether the command was sent, and a flag an earlier version set all stay until the operator's statement. Only the verified replacement of a supplied device resolves a pending effect without one.

Why decision 6: a refusal is an answer, yet one plain refusal stopped a run on a physical device until the operator's statement. The next write needs to know that the refused request is over and what state the device is in. The rejection says the first, and the readings say the second. The model is under test, so its word is not enough: a model that calls the acceptance a refusal would clear a write that happened. The reading before the request settles two cases that a reading after it cannot. A device that already held the requested state looks as if it had carried the request out. A device that stores another value, such as the nearest it allows, and answers with an error looks as if nothing had changed. The owner was shown two other ways: keep decision 2 as it was, or trust a declared rejection without a check ([run-faults ticket 11](../../.scratch/resolved.md#run-faults-ticket-11)).

A refused actuation stays uncertain as before, since it may have moved something that no read shows. So does a write that the device ignores or answers with what the model does not declare: the device may still be at work on the request, so an unchanged reading settles nothing.

The cost of decision 6: a reading of each of these states before every write, also before one that the device accepts. The check is as good as the table. It misses a change that no row lists, that no read reports or that comes only later, as decision 2 does for a write that the device accepts. A package holds no table, so a managed session and `serve` still stop at a refusal.

Why decision 7: some devices take several requests for one task, and a refusal of a later one rightly stays uncertain, since the device may hold a part of the write back and no reading shows it. So does a write that the device ignores. One such write blocked every later write of its stage, although the configurator replaces a supplied device for it as soon as the worker has ended. A new device settles what no reading can, because nothing of the uncertain write is left in it. The worker asks for it. The configurator does not replace the device by itself, because the readings after a failed write are evidence and are gone with the device.

The cost of decision 7: what the earlier calls set is gone, and the worker has to set it again. The provider must take `replace` while a worker runs ([client interface](../client-interface.md#the-control-endpoint), version 8). Fresh reuse gets one tool that its package does not hold. The limit ends the loop of a worker that sends a failing write again after each replacement. Three is a judgement: no run has measured it.

The cost: a write the configurator could not start, because the checked copy of the package was refused or could not be read back, still stays uncertain, although nothing reached the device.
