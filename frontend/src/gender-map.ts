// 性别值域映射（F4）：前端 enum（male/female/unknown）↔ 后端值域（男/女/未知）。
// 提交边界把前端 enum 映射为后端值域，避免把英文原值发给 /glossary/fix 或 nlp-fix-apply。
// 镜像 SegmentFeed.normalizeGender（后端 男/女/未知 → 前端 male/female/unknown）。

const GENDER_TO_BACKEND: Record<string, string> = {
  male: "男",
  female: "女",
  unknown: "未知",
};

// 前端 enum → 后端值域（提交边界用）。
export function genderToBackend(g: string | undefined): string {
  if (!g) return "未知";
  return GENDER_TO_BACKEND[g] ?? "未知";
}

const BACKEND_TO_GENDER: Record<string, string> = {
  男: "male",
  女: "female",
  未知: "unknown",
};

// 后端值域 → 前端 enum（读入边界用；空串/未知值一律 unknown）。
// glossary 读链此前缺这层，男/女到前端全掉进 unknown（TermCard fallback）。
export function genderFromBackend(g: string | undefined): string {
  if (!g) return "unknown";
  return BACKEND_TO_GENDER[g] ?? "unknown";
}
