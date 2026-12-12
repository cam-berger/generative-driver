# Modbus RTU experiment (2026-12-10)

What `interface-model/7` can and cannot state about a Modbus RTU device, measured with the repository's own engine,
qualifier and behaviour check at `main` `66e9b87`. It is scripted evidence: no worker, no emulated firmware and no
physical device took part. The [research note](../../../docs/research/2026-12-10-modbus-rtu.md) discusses the results.

| File | What it is |
| --- | --- |
| `results.txt` | The recorded output of `oracle.py`, `run_engine.py`, `run_checks.py` and `toy_dataonly.py`. Read this first. |
| `slave.py` | The simulated device: a pymodbus 3.16.3 server of RTU frames on a TCP socket, unit 1. |
| `oracle.py` | pymodbus's own client reading that device: an independent check of what it holds. |
| `make_model.py`, `model/model.json` | A Modbus model written by hand with the primitives of `interface-model/7`. |
| `run_engine.py` | Runs the model through `interface_runtime.engine.execute` and the TCP transport against the device. |
| `replies.json`, `run_checks.py` | The offline qualifier and behaviour check on the same model. |
| `toy_dataonly.py` | The same qualifier on an invented device with no Modbus in it, with and without the opcode in the reply. |
| `followup_checks.py`, `results-followup.txt` | Which fault an invalid frame is given today, and the frame the qualifier builds for its `mutate` case. |

## Run it again

```sh
python -m venv .venv && ./.venv/bin/pip install pymodbus==3.16.3 pyserial
export PYTHONPATH=../../../src
./.venv/bin/python make_model.py model
./.venv/bin/python slave.py 15020 & SLAVE=$!            # the simulated device, on a port nothing else listens on
sleep 2 && kill -0 $SLAVE &&                            # go on only while it runs,
./.venv/bin/python oracle.py 15020 &&                   # and only once an independent client has read it
./.venv/bin/python run_engine.py model 15020
kill $SLAVE
./.venv/bin/python run_checks.py model replies.json     # the rest needs no device
./.venv/bin/python toy_dataonly.py
./.venv/bin/python followup_checks.py model replies.json
```

If the port is taken, the simulated device exits and the two device commands do not run. If it has not bound within the
two seconds, `oracle.py` cannot connect and exits with an error, and the engine does not run. The engine verifies the
model's identity before each operation: a listener that does not answer with a valid frame beginning `0103041234`
receives the identity read and no write, and one that does can receive the write.

Run again from this folder on 2026-12-10: the output equalled `results.txt` in every line but the timings, and
`make_model.py` wrote `model/model.json` byte for byte.

## What it shows

1. Reads of holding registers, input registers and coils, and a write of one register, work.
2. The standard's exception reply is not received as a rejection: a `frame` read fails with `framing`, an `exact` write
   times out at its deadline, and both carry `fault: model`.
3. Only an `up_to` read recognises the exception. That form checks no CRC and fails the qualifier.
4. The qualifier fails five of six correct reads with a checked CRC. The sixth, `identify`, passes because its data is
   constant. The invented device fails in the same way, so the cause is not Modbus: a reply that is data alone has
   nothing to pin.
5. One of the two failing guards is a defect of the qualifier. Its `mutate` case changes a byte of the frame header and
   then rebuilds the header, so the frame it sends is the positive reply (`results-followup.txt`).
6. A float32 stored low word first decodes to 2.36e-41 or -2.74e-12 where the value is 21.5. A float64 has no decoder.
7. A reply with a wrong CRC is given `integrity` and `fault: host` today, while wrong sync bytes are given `framing` and
   `fault: model`.
