"""The numbers of ADR 0013: what a count of devices can show. Exact binomial sums, standard library only.

    python .scratch/generality-eval/experiment/intervals.py

`results.txt` beside this file is the recorded output, 2026-12-23.
"""
from itertools import combinations_with_replacement
from math import comb


def _bisect(small):
    """The point in 0 to 1 where `small(p)` turns from true to false."""
    low, high = 0.0, 1.0
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if small(middle) else (low, middle)
    return (low + high) / 2


def binomial(devices, p):
    """The chance of each count of passes among `devices` that each pass with chance `p`."""
    return [comb(devices, k) * p**k * (1 - p)**(devices - k) for k in range(devices + 1)]


_KEPT = {}


def interval(passes, devices, miss=0.05):
    """The two-sided Clopper-Pearson interval, 95% unless `miss` says otherwise."""
    key = passes, devices, miss
    if key not in _KEPT:
        low = _bisect(lambda p: sum(binomial(devices, p)[passes:]) < miss / 2) if passes else 0.0
        high = _bisect(lambda p: sum(binomial(devices, p)[:passes + 1]) > miss / 2) if passes < devices else 1.0
        _KEPT[key] = low, high
    return _KEPT[key]


def unequal(chances):
    """As `binomial`, for devices whose chances differ."""
    counts = [1.0]
    for p in chances:
        counts = [(counts[k] * (1 - p) if k < len(counts) else 0) + (counts[k - 1] * p if k else 0)
                  for k in range(len(counts) + 1)]
    return counts


def sign_test(better, worse):
    """The exact two-sided sign test on the devices whose result changed."""
    changed = better + worse
    return min(1.0, 2 * sum(comb(changed, k) for k in range(max(better, worse), changed + 1)) / 2**changed)


def detected(devices, better, worse):
    """The chance that the sign test finds, at 0.05, a change that turns a share `better` of the devices from a failure
    to a pass and a share `worse` the other way."""
    return sum(comb(devices, b) * comb(devices - b, w) * better**b * worse**w * (1 - better - worse)**(devices - b - w)
               for b in range(devices + 1) for w in range(devices + 1 - b) if b > w and sign_test(b, w) <= 0.05)


def main():
    print('1. Lower end of the interval, by devices and failures')
    for devices in (3, 5, 6, 10, 17, 30, 34, 41):
        ends = [interval(devices - failures, devices)[0] for failures in range(min(4, devices))]
        print(f'   {devices:2}  ' + '  '.join(f'{end:.3f}' for end in ends))

    print('2. Fewest devices whose lower end reaches a bar, with 0, 1, 2 and 3 failures')
    for bar in (0.5, 0.8, 0.9):
        print(f'   {bar}  ', [next(n for n in range(f + 1, 200) if interval(n - f, n)[0] >= bar) for f in range(4)])

    print('3. Chance that the lower end reaches 0.8, by devices, when one run works 0.9, 0.95 and 0.98 of the time')
    for devices in (17, 30, 34, 41):
        fewest = next(k for k in range(devices + 1) if interval(k, devices)[0] >= 0.8)
        print(f'   {devices}  ' + '  '.join(f'{sum(binomial(devices, p)[fewest:]):.2f}' for p in (0.9, 0.95, 0.98)))

    print('4. Share of the time the interval holds the average rate when five types of six devices each have their own')
    held = []
    for rates in combinations_with_replacement((0.0, 0.2, 0.4, 0.5, 0.6, 0.8, 0.9, 1.0), 5):
        counts, average = unequal([rate for rate in rates for _ in range(6)]), sum(rates) / 5
        held.append(sum(chance for k, chance in enumerate(counts)
                        if interval(k, 30)[0] - 1e-9 <= average <= interval(k, 30)[1] + 1e-9))
    print(f'   at least {min(held):.3f} over {len(held)} mixes of rates')

    print('5. Standard deviation of the estimated rate from 30 runs: one on each of 30 devices, three on each of 10')
    for name, mix in (('every device passes 0.8 of its runs', ((1.0, 0.8),)),
                      ('half pass 0.95, half 0.65', ((0.5, 0.95), (0.5, 0.65))),
                      ('0.8 of devices always pass, the rest never', ((0.8, 1.0), (0.2, 0.0)))):
        mean = sum(share * p for share, p in mix)
        between = sum(share * (p - mean)**2 for share, p in mix)
        within = sum(share * p * (1 - p) for share, p in mix)
        print(f'   {((between + within) / 30)**0.5:.3f}  {((between + within / 3) / 10)**0.5:.3f}  '
              f'passes all three {sum(share * p**3 for share, p in mix):.2f}  {name}')

    print('6. Sign test on the devices whose result changed (better, worse): p')
    changes = (5, 0), (6, 0), (7, 1), (8, 1), (10, 2)
    print('   ' + '  '.join(f'({better}, {worse}): {sign_test(better, worse):.3f}' for better, worse in changes))

    print('7. Chance of finding a change that turns 0.2, 0.3 of devices to a pass, by devices: none turns to a failure,'
          ' 0.05 do')
    for devices in (18, 30, 48, 60):
        none, some = ('  '.join(f'{detected(devices, better, worse):.2f}' for better in (0.2, 0.3))
                      for worse in (0.0, 0.05))
        print(f'   {devices}  {none}   {some}')

    print('8. Agreement of a second run: all of m devices agree, half of them do')
    for m in (5, 10, 20):
        low, high = interval(m // 2, m)
        print(f'   {m:2}  {interval(m, m)[0]:.2f} to 1.00   {low:.2f} to {high:.2f}')


if __name__ == '__main__':
    main()
