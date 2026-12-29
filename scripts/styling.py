"""Use the same categorical fill colours in both renderers."""
PALETTE = ['#91d2ca','#edc080','#89bada','#60b6aa','#e2a38b','#b9ce99','#b1b4d1']

def district_colors(data):
    assigned = {}
    for key, geo in data.geometry.items():
        neighbours = {assigned.get(data.index[j]) for j in data.sindex.query(geo,predicate='intersects')}
        assigned[key] = next((s for s in PALETTE if s not in neighbours), PALETTE[len(assigned)%len(PALETTE)])
    return assigned
