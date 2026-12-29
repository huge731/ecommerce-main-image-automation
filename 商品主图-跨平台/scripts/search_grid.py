"""Offline search-grid experiment. Keep the mapping outside reviewer folders."""
import argparse
import json
import random
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont


def build(config, out):
    spec = json.loads(config.read_text(encoding='utf-8-sig'))
    columns = spec.get('columns', 4)
    if type(columns) is not int or not 1 <= columns <= 12:
        raise ValueError('Expected 1 to 12 columns')
    if not spec['candidates'] or not any(spec['competitors'].values()):
        raise ValueError('A candidate and a competitor are required')
    out.mkdir(parents=True, exist_ok=False)
    images = {}
    for name, path in spec['candidates'].items():
        if not re.fullmatch(r'[a-zA-Z0-9_-]+', name):
            raise ValueError('Use a simple candidate name')
        with Image.open(config.parent / path) as src:
            if src.size not in ((800, 800), (1000, 1000)):
                raise ValueError('Expected 800px or 1000px square')
            images[name] = src.convert('RGB')
            for size in (375, 180, 120):
                images[name].resize((size, size), Image.Resampling.LANCZOS).save(out / f'{name}-{size}.png')
    for source, boxes in spec['competitors'].items():
        with Image.open(config.parent / source) as src:
            for i, box in enumerate(boxes):
                if not (0 <= box[0] < box[2] <= src.width and 0 <= box[1] < box[3] <= src.height):
                    raise ValueError('Invalid screenshot crop')
                images[f'{source}:{i}'] = src.crop(box).convert('RGB')
    order = list(images)
    if 'seed' in spec:
        random.Random(spec['seed']).shuffle(order)
    else:
        random.SystemRandom().shuffle(order)
    for group in ('X', 'Y'):
        folder = out / group
        folder.mkdir()
        grid = Image.new('RGB', (columns * 188, ((len(order)+columns-1)//columns)*214), 'white')
        singles = out / f'{group}-single'
        singles.mkdir()
        for i, name in enumerate(order):
            thumb = images[name].resize((180, 180), Image.Resampling.LANCZOS)
            thumb.save(singles / f'{i+1}.png')
            grid.paste(thumb,
                       (4 + i % columns * 188, 4 + i // columns * 214))
            ImageDraw.Draw(grid).text((94 + i % columns * 188, 196 + i // columns * 214),
                                      str(i+1), fill='black', anchor='mm', font=ImageFont.load_default(size=17))
        grid.save(folder / 'grid.png')
        (out / f'{group}-private.json').write_text(json.dumps(order, ensure_ascii=False), encoding='utf8')
        order.reverse()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="Path to grid JSON config")
    parser.add_argument("out", type=Path, help="Output directory (must not exist)")
    return parser.parse_args(argv)


if __name__ == '__main__':
    args = parse_args()
    build(args.config, args.out)
