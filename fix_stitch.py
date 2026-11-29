p='build/stitch.py'
s=open(p,encoding='utf-8').read()
s=s.replace("""    corners = [image.getpixel(p) for p in ((0, 0), (image.width - 1, 0),
                                           (0, image.height - 1), (image.width - 1, image.height - 1))]
    from collections import Counter
    return Counter(corners).most_common(1)[0][0], tolerance""","""    corners = [image.getpixel(p) for p in ((0, 0), (image.width - 1, 0),
                                           (0, image.height - 1), (image.width - 1, image.height - 1))]
    from collections import Counter
    return Counter(corners).most_common(1)[0][0]""")
open(p,'w',encoding='utf-8').write(s)
print('fixed background() return value')
