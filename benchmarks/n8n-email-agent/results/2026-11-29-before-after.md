| set / task / mode | correct (before → after) | $ per run | s per run | runs with a reroute | models after |
|---|---|---|---|---|---|
| all / easy / auto | 10/10 → 10/10 | 0.0011 → 0.0044 | 7.4 → 10.8 | 0 → 0 | gpt-6.1-terra |
| all / easy / cheap | 10/10 → 10/10 | 0.0011 → 0.0004 | 11.8 → 8.6 | 9 → 0 | gpt-6-luna |
| all / easy / fast | 10/10 → 10/10 | 0.0015 → 0.0098 | 14.7 → 8.8 | 8 → 0 | gpt-5.6-terra |
| all / hard / auto | 3/10 → 10/10 | 0.0021 → 0.0046 | 14.0 → 11.6 | 0 → 0 | gpt-6.1-terra |
| all / hard / cheap | 3/10 → 1/10 | 0.0018 → 0.0006 | 14.0 → 9.9 | 9 → 0 | gpt-6-luna |
| all / hard / fast | 7/10 → 10/10 | 0.0027 → 0.0106 | 17.4 → 13.0 | 9 → 0 | gpt-5.6-terra |
| no-anthropic / easy / auto | 10/10 → 10/10 | 0.0073 → 0.0043 | 16.4 → 13.4 | 9 → 0 | gpt-6.1-terra |
| no-anthropic / easy / cheap | 10/10 → 10/10 | 0.0010 → 0.0005 | 11.4 → 13.1 | 9 → 0 | gpt-6-luna |
| no-anthropic / easy / fast | 10/10 → 10/10 | 0.0027 → 0.0097 | 29.2 → 11.1 | 3 → 0 | gpt-5.6-terra |
| no-anthropic / hard / auto | 4/10 → 10/10 | 0.0098 → 0.0046 | 13.8 → 11.1 | 10 → 0 | gpt-6.1-terra |
| no-anthropic / hard / cheap | 4/10 → 0/10 | 0.0011 → 0.0006 | 11.3 → 12.3 | 10 → 0 | gpt-6-luna |
| no-anthropic / hard / fast | 1/10 → 10/10 | 0.0093 → 0.0103 | 11.1 → 8.8 | 9 → 0 | gpt-5.6-terra |

before: 82/120 correct

after: 101/120 correct
