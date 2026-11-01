"""Fuse ranked original/expanded retrieval pools without changing evidence text."""


def fuse_query_results(variants, limit, rrf_k=60):
    merged = {}
    for name, rows in variants.items():
        seen = set()
        for rank, row in enumerate(rows, 1):
            key = row['document_id'], row['chunk_index']
            if key in seen:
                raise ValueError('Duplicate evidence in a query candidate pool.')
            seen.add(key)
            if key in merged and any(merged[key].get(f) != row.get(f) for f in ('id', 'content', 'filename')):
                raise RuntimeError('Document evidence changed between retrieval queries. Retry.')
            item = merged.setdefault(key, {**row, 'rrf_score': 0.0, 'query_matches': {}})
            item['query_matches'][name] = {
                'rank': rank, 'rrf_score': row['rrf_score'],
                **{field: row.get(field) for field in ('dense_rank','dense_distance','sparse_rank','sparse_score')},
            }
            item['rrf_score'] += 1 / (max(1, rrf_k) + rank)
    # Equal weights; on equal fused scores prefer evidence from the original query.
    return sorted(merged.values(), key=lambda r: (-r['rrf_score'],
                  r['query_matches'].get('original', {}).get('rank', float('inf')),
                  r['document_id'], r['chunk_index']))[:limit]
