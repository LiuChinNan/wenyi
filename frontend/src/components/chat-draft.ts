// 术语研议 chat 的乐观草稿行：研究请求在途时显示的临时行（最小实现）。
export function researchingDraftLine(term: string): string {
  return `正在研究术语「${term}」…（LLM 深度研究中，请稍候）`;
}
