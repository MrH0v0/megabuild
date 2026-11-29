"""V6 block-budget model: estimate shell-construction cost for candidate scales.

Buildings are built as shells (facade 1-2 thick, roof 1, sparse floor plates), which is
how large Minecraft builds stay affordable. Prints a scenario table.

Run:  python build/v6_budget.py
"""


def building_blocks(width, depth, height, floor_h=10, shell=1.0, plate_ratio=0.3):
    facade = 2 * (width + depth) * height * shell
    roof = width * depth
    plates = width * depth * (height / floor_h) * plate_ratio
    return facade + roof + plates


def scenario(name, city_w, city_d, h, coverage=0.55, unit_per_frac=40.0):
    # number of buildings: the built footprint divided by the average unit footprint
    footprint = city_w * city_d
    built = footprint * coverage
    unit = (unit_per_frac * 0.9) * unit_per_frac          # ~40 x 36 footprint
    count = built / unit
    avg_h = h * 0.10                                        # buildings ~10% of total height
    per = building_blocks(unit_per_frac, unit_per_frac * 0.9, avg_h)
    fabric = count * per
    # terrain + terrace shells: footprint, 2 shell layers + platform slabs
    terrain = footprint * 0.35
    # landmarks: portal, viaducts, citadel, spire clusters
    landmarks = (city_w * h) * 0.10
    total = fabric + terrain + landmarks
    return dict(name=name, W=city_w, D=city_d, H=h, hw=round(h / city_w, 2),
                units=int(count), unit_blocks=int(per), fabricM=round(fabric / 1e6, 1),
                terrainM=round(terrain / 1e6, 1), landmarkM=round(landmarks / 1e6, 1),
                totalM=round(total / 1e6, 1))


def main():
    rows = [
        scenario('v5 实际', 640, 640, 371, coverage=0.60, unit_per_frac=12),
        scenario('S1 保守', 1600, 900, 800),
        scenario('S2 折中', 2400, 1300, 1200),
        scenario('S3 图鉴上限', 3200, 1800, 1600),
        scenario('S4 图鉴上限-厚壳', 3200, 1800, 1600, coverage=0.65),
    ]
    head = f"{'方案':<14}{'W':>6}{'D':>6}{'H':>6}{'H/W':>6}{'栋数':>7}{'单栋':>8}{'街区M':>8}{'地形M':>8}{'地标M':>8}{'合计M':>8}"
    print(head)
    for r in rows:
        print(f"{r['name']:<14}{r['W']:>6}{r['D']:>6}{r['H']:>6}{r['hw']:>6}{r['units']:>7}"
              f"{r['unit_blocks']:>8}{r['fabricM']:>8}{r['terrainM']:>8}{r['landmarkM']:>8}{r['totalM']:>8}")
    print()
    print('参考图鉴自估：1,000 万 – 3,000 万方块（未说明是否空壳）')
    print('实测填充速度：约 300 万方块/秒（scour 63,958,273 格 / 17.7 s）')


if __name__ == '__main__':
    main()
