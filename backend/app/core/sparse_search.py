"""Bounded English sparse-query features and parameterized ranking."""
import re

STOPWORDS = set('a an and are as at be by can do does for from how i if in is it its me my of on or '
                'that the there this to was what when where which who why will with you your'.split())
TOKEN = re.compile(r'/?[A-Za-z0-9]+(?:[-_./][A-Za-z0-9]+)*')


def terms(text):
    result = []
    for token in TOKEN.findall(text or ''):
        token = token.lower()
        if (len(token) > 1 or token.isdigit()) and token not in STOPWORDS and token not in result:
            result.append(token)
    return result


def tsquery(tokens, join=' | '):
    # Lexer excludes quotes, backslashes and tsquery operators.
    return join.join(token if token.isalnum() else "'" + token + "'" for token in tokens)


def sparse_features(text, expansion_terms=()):
    original = terms(text)[:24]
    extras = [t for t in terms(' '.join(expansion_terms)) if t not in original][:min(8, 24-len(original))]
    phrases = []
    for pair in re.findall(r'"([^"\n]{1,160})"|“([^”\n]{1,160})”', text or ''):
        phrase = (pair[0] or pair[1]).strip()
        if len(terms(phrase)) >= 2 and phrase not in phrases:
            phrases.append(phrase)
    anchors = [t for t in original if any(c.isdigit() for c in t) or any(c in t for c in '/_.')][:8]
    return dict(original=tsquery(original), expansion=tsquery(extras), combined=tsquery(original+extras),
                conjunction=tsquery(original, ' & '), phrases=phrases[:3], anchors=anchors)


def sparse_query(text, expansion_terms=()):
    return sparse_features(text, expansion_terms)['combined']


def sparse_score_sql(features):
    expression = "to_tsvector('english', c.content)"
    pieces, args = [], []
    if features['original']:
        pieces.append(f"ts_rank_cd({expression}, to_tsquery('english', %s), 32)")
        args.append(features['original'])
        pieces.append(f"0.5 * ({expression} @@ to_tsquery('english', %s))::int")
        args.append(features['conjunction'])
    if features['expansion']:
        pieces.append(f"0.25 * ts_rank_cd({expression}, to_tsquery('english', %s), 32)")
        args.append(features['expansion'])
    for phrase in features['phrases']:
        pieces.append(f"1.0 * ({expression} @@ phraseto_tsquery('english', %s))::int")
        args.append(phrase)
    for token in features['anchors']:
        pattern = r'(?<![[:alnum:]_./-])' + re.escape(token) + r'(?![[:alnum:]_/-]|[.][[:alnum:]])'
        pieces.append('2.0 * (c.content ~* %s)::int')
        args.append(pattern)
    return ' + '.join(pieces) or '0.0', tuple(args)
