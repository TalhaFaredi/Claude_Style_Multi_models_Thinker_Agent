# Evaluation: hmmt2026-clean

Items compared (all systems finished): 16

| System | Accuracy | 95% CI | Correct | $ per item | $ per solved | Output tokens per item | p50 seconds |
|---|---|---|---|---|---|---|---|
| single:anthropic/claude-sonnet-5.5 | 87.5% | 69-100% | 14 | 0.0198 | 0.0227 | 1944 | 11 |
| ladder-open | 68.8% | 44-88% | 11 | 0.0166 | 0.0241 | 11286 | 64 |
| ladder-max | 68.8% | 44-88% | 11 | 0.0166 | 0.0241 | 13359 | 78 |
| single:deepseek/deepseek-v4.1-flash-1017 | 62.5% | 38-88% | 10 | 0.0029 | 0.0047 | 5517 | 25 |
| single:openai/gpt-6.1-sol | 50.0% | 25-75% | 8 | 0.0104 | 0.0208 | 1010 | 20 |

Pareto front (no other system is both more accurate and cheaper): single:deepseek/deepseek-v4.1-flash-1017, single:anthropic/claude-sonnet-5.5, ladder-open

Paired comparison against ladder-max (McNemar chi2 > 3.84 is significant at 5%):

| System | Ref right, this wrong | This right, ref wrong | chi2 | Acc diff (ref - this) | 95% CI |
|---|---|---|---|---|---|
| single:deepseek/deepseek-v4.1-flash-1017 | 2 | 1 | 0.00 | +6.2 pts | -12 to +25 |
| single:anthropic/claude-sonnet-5.5 | 0 | 3 | 1.33 | -18.8 pts | -38 to +0 |
| single:openai/gpt-6.1-sol | 3 | 0 | 1.33 | +18.8 pts | +0 to +38 |
| ladder-open | 1 | 1 | 0.50 | +0.0 pts | -19 to +19 |
