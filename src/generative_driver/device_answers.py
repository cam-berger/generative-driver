"""What workers are told about a device's answers.

A device that rejects a request with a reply the model declares as an error, or that ignores it, has answered. The
owner decided that such an answer is not a failure (`.scratch/learning-loop/spec.md`): a driver is equivalent to its
firmware when it sends the request and reports the answer. The interpret skill and task texts under `resources/` give
the rule to the workers that write a model. `REPAIRING` gives it to the worker that repairs one from a device
difference, so a repair does not force a request through; `ANSWERED` says what the answers listed beside that
difference are. `TESTING` tells a probe or ground worker how to test the rows of the model's behaviour table
(`.scratch/pilot-20261127/issues/02-answers-are-not-differences.md`, part G), and what a test needs that the device
could not confirm (`.scratch/unobserved-conditions/spec.md`, section 4)."""

REPAIRING = ("A device rejection or silence that the firmware explains is the device's answer, not a defect: keep the "
             'operation as it is and say in its description when the firmware rejects or ignores the request. Never '
             'send a command that belongs to another task so that a request succeeds: the caller owns that step.')

ANSWERED = ('device_answers lists the rejections and silences the device gave that rows of the behaviour table '
            "predict: the device's answers, not a defect. On their own they are no reason to change those "
            'operations or rows; a difference listed for the same row still is.')

TESTING = ("Call behaviour_status first: it lists the rows of the model's behaviour table and what is already "
           'checked. Name the row on every device call. Where it reports no table, make the device calls without '
           '`row`. Test each row of a read operation and each accepts row of a '
           'write once; then stop. List the rows you could not reach under unresolved, with the reason. Never send a '
           'write to provoke a rejection or silence. A condition_not_met result is information: bring the device to '
           "the row's condition with the operations the model has, or test another row. A result whose `row` holds "
           '`unobserved` did not count: the device cannot show the condition it names. Bring the device into that '
           "state by a known sequence of the model's operations and name the row again. If you cannot, list the row "
           'under unresolved with that reason.')


def listed(accepted, revision):
    """The predicted answers the configurator listed (`configurator.device_answers`) in the notes of the accepted
    handoffs of `revision`, in order: what a repair of that revision is given as context."""
    answers = []
    for handoff in accepted or ():
        notes = (handoff.get('notes') or {}).get('inline') if handoff.get('revision', 0) == revision else None
        configurator = notes.get('configurator') if isinstance(notes, dict) else None
        found = configurator.get('device_answers') if isinstance(configurator, dict) else None
        answers.extend(answer for answer in found or [] if isinstance(answer, dict))
    return answers
