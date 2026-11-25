"""RRF（Reciprocal Rank Fusion）：把多路检索排名融合成一个分数（§2.3）。"""


def rrf_fuse(rankings: list[list[str]], k: int = 60) -> dict[str, float]:
    """输入多路候选 id 排名（各路已按相关度降序），输出融合分数。

    score(d) = Σ 1/(k + rank_i(d))；只出现在部分路中的候选同样参与融合。
    """
    fused: dict[str, float] = {}
    for ranking in rankings:
        for pos, cid in enumerate(ranking, start=1):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (k + pos)
    return fused
