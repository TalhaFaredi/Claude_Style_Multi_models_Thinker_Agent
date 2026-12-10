# Evaluation: aime2026-final

Items compared (all systems finished): 30

| System | Accuracy | 95% CI | Correct | $ per item | $ per solved | Output tokens per item | p50 seconds |
|---|---|---|---|---|---|---|---|
| single:openai/gpt-6.1-sol | 100.0% | 100-100% | 30 | 0.0127 | 0.0127 | 1232 | 23 |
| single:anthropic/claude-sonnet-5.5 | 96.7% | 90-100% | 29 | 0.0210 | 0.0217 | 2048 | 11 |
| hive-open-v3 | 90.0% | 77-100% | 27 | 0.0195 | 0.0217 | 5442 | 32 |
| single:deepseek/deepseek-v4.1-flash-1017 | 80.0% | 63-93% | 24 | 0.0023 | 0.0028 | 4630 | 20 |

Pareto front (no other system is both more accurate and cheaper): single:deepseek/deepseek-v4.1-flash-1017, single:openai/gpt-6.1-sol

Paired comparison against hive-open-v3 (McNemar chi2 > 3.84 is significant at 5%):

| System | Ref right, this wrong | This right, ref wrong | chi2 | Acc diff (ref - this) | 95% CI |
|---|---|---|---|---|---|
| single:anthropic/claude-sonnet-5.5 | 1 | 3 | 0.25 | -6.7 pts | -20 to +7 |
| single:deepseek/deepseek-v4.1-flash-1017 | 6 | 3 | 0.44 | +10.0 pts | -10 to +30 |
| single:openai/gpt-6.1-sol | 0 | 3 | 1.33 | -10.0 pts | -23 to +0 |
