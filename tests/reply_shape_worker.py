"""The scripted worker of `generative-driver smoke` for a run on a stand-in device of `tests/reply_shape_devices.py`:
it does every stage as that worker does, and its interpret stage hands on that device's model and behaviour table in
place of the smoke's own. Its runs show that the kit's machinery carries such a model through a whole run, never a
model's ability."""
import json


def main(device):
    """Run the worker for `device`, `pump` or `shell`. The model holds the device's reads alone: the scripted probe
    calls every operation of a model with no parameters."""
    from generative_driver import scripted_worker
    import reply_shape_devices as devices

    def interpret(workspace):
        model = workspace / 'model.json'
        written = getattr(devices, device + '_model')(write=False)
        model.write_text(json.dumps(written, indent=2), encoding='utf-8')
        table = getattr(devices, device + '_behaviour')(write=False)
        (workspace / 'behaviour.json').write_text(json.dumps(table, indent=2), encoding='utf-8')
        return ('Wrote the stand-in ' + device + '\'s model and its behaviour table',
                [scripted_worker._artifact(model, 'model')])

    scripted_worker._interpret = interpret
    scripted_worker.main()
