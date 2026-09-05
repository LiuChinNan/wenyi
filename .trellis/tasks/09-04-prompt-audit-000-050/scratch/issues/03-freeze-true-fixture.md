# 03: 凍結 TRUE translator fixture

**What to build:** 把一對 TRUE translator send/recv（request messages + response `translations`，含等長契約基線 `len == n`）凍成 fixture 拷貝，供未來 trim A/B 比對。只讀拷貝，不改源。

**Blocked by:** 01 (複用同一 harness 找 TRUE call)。

**Status:** ready-for-agent

- [ ] fixture JSON 落盤，含來源錨點（file:line）
- [ ] fixture 自描述：stage、段數 n、response 長度、契約狀態
