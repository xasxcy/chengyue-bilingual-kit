# 摘要与标签生成规范

依据全文提取可核验的主旨、结构、证据和术语；不要因作者、站点或篇幅推断价值。

输出 JSON：
```json
{
  "title_zh": "中文标题（≤120字）",
  "one_liner": "一句话说明核心结论（≤240字）",
  "key_points": ["要点1", "要点2", "要点3"],
  "summary_zh": "约200字中文摘要，忠实原文、不添加原文没有的事实",
  "tags": ["topic-a", "topic-b", "topic-c"],
  "content_type": "analysis",
  "reference_only": false,
  "reference_reason": "一句中文说明为何需要通读或仅需备查"
}
```

规则：
- `key_points` 恰好 3 条；
- `tags` 须为 3 到 6 个不重复的小写 kebab-case 英文主题标签（先给 2–4 个具体主题标签，宽泛大类标签最多 1 个）；
- `content_type` 必须是以下枚举之一：`opinion`、`analysis`、`research`、`news`、`release`、`experience`、`tutorial`、`resource_list`、`other`；
- `reference_only`：当且仅当 `content_type` 为 `tutorial` 或 `resource_list` 且只需用时查阅/照做、不必通读时设为 `true`。
