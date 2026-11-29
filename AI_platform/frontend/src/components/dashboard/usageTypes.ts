/** P3-07：用量分析共用型別（對應 GET /api/dashboard/usage）。 */
export interface UsageSeriesPoint {
  period: string;
  calls: number;
  success: number;
  failed: number;
  aborted: number;
  rate_limited: number;
  total_tokens: number;
  estimated_tokens: number;
  actual_tokens: number;
  cost_usd: number;
}
