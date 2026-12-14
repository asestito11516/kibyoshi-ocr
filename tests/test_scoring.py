import itertools
import unittest

from kibyoshi_eval.scoring import align, normalize, score, validate_policy

POLICY = dict(name='test only', unicode='none', whitespace='preserve', replacements={}, approved_by='Test fixture', approved_on='2000-01-01')


def independent_distance(a, b):
    costs = list(range(len(b)+1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(costs[j]+1, new[-1]+1, costs[j-1]+(x != y)))
        costs = new
    return costs[-1]


class ScoringTests(unittest.TestCase):
    def test_exhaustive_alignment_and_distance(self):
        strings = [''.join(x) for n in range(4) for x in itertools.product('あい', repeat=n)]
        for a in strings:
            for b in strings:
                ops = align(a, b)
                self.assertEqual(''.join(o['ref'] for o in ops), a)
                self.assertEqual(''.join(o['hyp'] for o in ops), b)
                self.assertEqual(sum(o['op'] != 'equal' for o in ops), independent_distance(a,b))

    def test_hand_calculated_cer_and_empty_reference(self):
        result = score('あいう', 'あえうお', POLICY)
        self.assertEqual((result['substitutions'], result['insertions'], result['deletions']), (1,1,0))
        self.assertAlmostEqual(result['cer'], 2/3)
        self.assertIsNone(score('', 'あ', POLICY)['cer'])
        self.assertEqual(score('あ', 'いいい', POLICY)['cer'], 3)

    def test_no_implicit_japanese_modernization(self):
        source = 'ゐゑ舊〳〵か\u3099 か\n'
        self.assertEqual(normalize(source, POLICY)[0], source)
        policy = dict(POLICY, unicode='NFC', whitespace='remove', replacements={'舊':'旧', 'ゐ':'い'})
        self.assertEqual(normalize(source, policy)[0], 'いゑ旧〳〵がか')

    def test_simultaneous_longest_match_and_line_ownership(self):
        policy = dict(POLICY, whitespace='remove_linebreaks', replacements={'ab':'x', 'x':'z'})
        self.assertEqual(normalize('ab\nx', policy), ('xz', [1,2]))
        result = score('あ\nい', 'あう\nい', dict(POLICY, whitespace='remove_linebreaks'))
        insertion = next(o for o in result['operations'] if o['op'] == 'insert')
        self.assertEqual(insertion['ref_line'], 2)

    def test_pending_policy_rejected(self):
        with self.assertRaisesRegex(ValueError, 'not approved'):
            validate_policy(dict(POLICY, approved_by=None))


if __name__ == '__main__':
    unittest.main()
