"""Shared checks for planning, composition and independent thumbnail readings."""
import hashlib
from itertools import combinations
from creative_brief import brief


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError('Design preflight failed: ' + reason)


def label(value):
    return isinstance(value, str) and bool(value.strip())


def words(value):
    return isinstance(value, list) and bool(value) and all(map(label, value))


def inside(box, zone):
    return zone[0] <= box[0] < box[2] <= zone[2] and zone[1] <= box[1] < box[3] <= zone[3]


def intersects(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def check(item, base):
    req = item.get('design_requirements')
    require(isinstance(req, dict), 'design_requirements')
    for key in ('product_identity', 'product_facts', 'semantic_targets_180', 'evidence', 'safe_zones'):
        require(isinstance(req.get(key), dict) and req[key], key)
    for key in ('purchase_reason', 'visual_memory', 'space_causality', 'strategy'):
        require(label(req.get(key)), key)
    require(words(req.get('reject_conditions')), 'reject_conditions')
    identity, facts, targets = (req[k] for k in ('product_identity', 'product_facts', 'semantic_targets_180'))
    for field in ('brand', 'name', 'spec', 'category'):
        require(label(identity.get(field)), 'identity.' + field)
        require(identity[field] == targets.get('product_name' if field == 'name' else field), 'semantic.' + field)
    require(words(targets.get('forbidden_misreads')), 'forbidden_misreads')
    require(words(facts.get('allowed')) and identity['spec'] in facts['allowed'], 'approved facts')
    require(isinstance(facts.get('forbidden'), list) and all(map(label, facts['forbidden'])), 'forbidden facts')
    require(req['evidence'].get('package_front') in ('user-provided', 'verified'), 'package evidence')
    require(req['evidence'].get('scene') in ('creative-simulation', 'verified'), 'scene evidence')
    require(item.get('scene_image') and not item.get('foreground_image'), 'clean scene_image required')
    require(not any(item.get(k) for k in ('headline', 'subtitle', 'badges')), 'use measured text_blocks')
    blocks = item.get('text_blocks')
    require(isinstance(blocks, list) and blocks and all(isinstance(b, dict) and label(b.get('text')) for b in blocks), 'text_blocks')
    copy = [b['text'].strip() for b in blocks]
    if item.get('brand_text'):
        copy.append(item['brand_text']['text'].strip())
    approved = facts['allowed'] + [identity[k] for k in ('brand', 'name', 'spec', 'category')]
    require(all(t in approved for t in copy), 'unapproved copy')
    spec_on_package = req['evidence'].get('spec_on_package') is True
    if spec_on_package:
        require(req['evidence'].get('package_front') in ('user-provided', 'verified'), 'spec_on_package requires verified package_front')
    required_identity = ('name', 'brand') if spec_on_package else ('name', 'brand', 'spec')
    require(all(identity[k] in copy for k in required_identity), 'visible identity')
    if 'pack_count' in facts:
        count = facts['pack_count']
        require(label(count) and count in facts['allowed'] and count in copy and count != identity['spec'], 'visible pack count')
    require(identity['category'] in ''.join(copy), 'visible category')
    require(not any(x in ''.join(copy) for x in facts['forbidden'] + targets['forbidden_misreads']), 'forbidden copy')
    require(item.get('visual_gate', {}).get('purchase_hook') in copy, 'visible purchase_hook')
    if item.get('logo'):
        logo = base / item['logo']['path']
        require(logo.is_file() and digest(logo) == req['evidence'].get('logo_sha256'), 'logo source')
    sources = req.get('product_sources')
    layers = item.get('product_layers', [item.get('product_layer')])
    require(isinstance(sources, list) and sources and isinstance(layers, list) and len(sources) == len(layers), 'product_sources')
    require(not ('product_layer' in item and 'product_layers' in item), 'ambiguous layers')
    hashes = []
    for src, layer in zip(sources, layers):
        require(isinstance(src, dict) and isinstance(layer, dict) and label(src.get('role')) and src['role'] == layer.get('role'), 'source role')
        path = (base / src['path']).resolve()
        require(path.is_file() and path == (base / layer['path']).resolve(), 'source path')
        require(src.get('sha256') == digest(path), 'source sha256')
        hashes.append(src['sha256'])
    zones = req['safe_zones']
    size = item.get('canvas_size', [1000, 1000])
    require(isinstance(size, list) and len(size) == 2 and all(type(n) == int and n >= 180 for n in size) and size[0] == size[1], 'square canvas')
    frame = [0, 0, *size]
    limits = zones.get('forbidden_overlap')
    require(isinstance(limits, list) and limits, 'forbidden_overlap')
    names = ('brand', 'title', 'product', 'action')
    optional_copy_zones = tuple(k for k in ('badge', 'hook') if k in zones)
    active_names = names + optional_copy_zones
    for box in [zones.get(k) for k in active_names] + limits:
        require(isinstance(box, list) and len(box) == 4 and all(type(v) == int for v in box) and inside(box, frame), 'invalid safe zone')
    for a, b in combinations(active_names, 2):
        if {a, b} != {'product', 'action'}:
            require(not intersects(zones[a], zones[b]), 'zone collision ' + a + '/' + b)
    for key in ('brand', 'title', *optional_copy_zones):
        require(not any(intersects(zones[key], box) for box in limits), 'protected region ' + key)
    return {'source_hashes': hashes, 'creative': brief(req), 'passed': True}


def layout(item, products, boxes, checks):
    req = item['design_requirements']
    zones = req['safe_zones']
    for product, source in zip(products, req['product_sources'], strict=True):
        require(product['source_sha256'] == source['sha256'], 'rendered source')
        require(inside(product['box'], zones['product']), 'product outside zone')
    for key, box in boxes:
        if box and key in ('logo', 'brand_text'):
            require(inside(box, zones['brand']), 'brand outside zone')
    for row, block in zip([c for c in checks if c["slot"].startswith("copy_")], item['text_blocks'], strict=True):
        if 'zone' in block:
            zone = block['zone']
            require(isinstance(zone, str) and zone in zones and zone in ('brand', 'title', 'badge', 'hook'), 'invalid copy zone')
        else:
            zone = 'brand' if block['text'].strip() == req['product_identity']['brand'] else 'title'
        require(inside(row['box'], zones[zone]), 'copy outside ' + zone)
    return {'passed': True, 'boxes': boxes, 'copy': [row['box'] for row in checks if 'box' in row]}


def review(item, preview, votes):
    targets = item['design_requirements']['semantic_targets_180']
    spec_on_package = item['design_requirements']['evidence'].get('spec_on_package') is True
    count = item['design_requirements']['product_facts'].get('pack_count')
    require(isinstance(votes, list), 'expected a list of readings')
    seen = set()
    errors = []
    for vote in votes:
        require(isinstance(vote, dict) and label(vote.get('reviewer')), 'reviewer')
        name = vote['reviewer'].strip().casefold()
        require(name and name not in seen and vote.get('preview_sha256') == digest(preview), 'duplicate or stale review')
        seen.add(name)
        for field in ('brand', 'product_name', 'category', 'spec'):
            actual = vote.get(field)
            if field == 'spec' and count:
                normalized = ''.join(str(actual).split()) if actual is not None else ''
                allowed_specs = (count, count + targets[field], targets[field] + count) if spec_on_package else (count + targets[field], targets[field] + count)
                matches = normalized in allowed_specs
            elif field == 'spec' and spec_on_package and (actual is None or (isinstance(actual, str) and actual.strip() in ('', 'on_package'))):
                matches = True
            else:
                matches = actual == targets[field]
            if not matches or any(t in str(actual) for t in targets['forbidden_misreads']):
                errors.append({'reviewer': name, 'field': field, 'read': actual})
    return {'status': 'failed' if errors else 'passed' if len(seen) >= 2 else 'pending', 'errors': errors, 'count': len(seen)}


if __name__ == '__main__':
    import sys
    from compose_main_image import main
    sys.argv.append('--preflight-only')
    raise SystemExit(main())
