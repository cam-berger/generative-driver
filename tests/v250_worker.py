"""The scripted worker of `generative-driver smoke` for a run on the stand-in modem: it does every stage as that worker
does, and its interpret stage hands on the model and the behaviour table of `tests/v250_modem.py` in place of the
smoke's own. Its runs show that the kit's machinery carries such a model through a whole run, never a model's
ability."""
import json


def main():
    from generative_driver import scripted_worker
    import v250_modem

    def interpret(workspace):
        model = workspace / 'model.json'
        model.write_text(json.dumps(v250_modem.model(), indent=2), encoding='utf-8')
        (workspace / 'behaviour.json').write_text(json.dumps(v250_modem.behaviour(), indent=2), encoding='utf-8')
        return ('Wrote the stand-in modem\'s model and its behaviour table',
                [scripted_worker._artifact(model, 'model')])

    scripted_worker._interpret = interpret
    scripted_worker.main()
