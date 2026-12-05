"""Write a simple STEP (ISO 10303-21, AP214) file of a box: the example part's CAD model.

Run:  python webapp/scripts/make_example_step.py
Writes webapp/frontend/examples/gp2y0a21.step (a 44.5 x 18.9 x 13.5 mm box, in mm).
"""

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "frontend" / "examples" / "gp2y0a21.step"
SIZE = (13.5, 44.5, 18.9)  # x (depth, beam direction), y (width), z (height), in mm


def box_step(name: str, size) -> str:
    lines: list[str] = []

    def add(text: str) -> int:
        lines.append(text)
        return len(lines)

    sx, sy, sz = (s / 2 for s in size)
    corners = [(x, y, z) for z in (-sz, sz) for y in (-sy, sy) for x in (-sx, sx)]
    points = [add(f"CARTESIAN_POINT('',({x:.4f},{y:.4f},{z:.4f}))") for x, y, z in corners]
    vertices = [add(f"VERTEX_POINT('',#{p})") for p in points]

    edges = {}

    def edge(a: int, b: int) -> tuple[int, bool]:
        """Edge between corner a and b (created once); returns (id, same direction as a→b)."""
        key = (min(a, b), max(a, b))
        if key not in edges:
            lo, hi = key
            d = [c2 - c1 for c1, c2 in zip(corners[lo], corners[hi])]
            length = sum(v * v for v in d) ** 0.5
            direction = add(f"DIRECTION('',({d[0] / length:.4f},{d[1] / length:.4f},{d[2] / length:.4f}))")
            vector = add(f"VECTOR('',#{direction},{length:.4f})")
            line = add(f"LINE('',#{points[lo]},#{vector})")
            edges[key] = add(f"EDGE_CURVE('',#{vertices[lo]},#{vertices[hi]},#{line},.T.)")
        return edges[key], a < b

    # Each face lists its corners counter-clockwise seen from outside, with its outward normal.
    faces_def = [
        ((0, 2, 3, 1), (0, 0, -1)), ((4, 5, 7, 6), (0, 0, 1)),
        ((0, 1, 5, 4), (0, -1, 0)), ((2, 6, 7, 3), (0, 1, 0)),
        ((0, 4, 6, 2), (-1, 0, 0)), ((1, 3, 7, 5), (1, 0, 0)),
    ]
    faces = []
    for loop, normal in faces_def:
        oriented = []
        for i in range(4):
            eid, forward = edge(loop[i], loop[(i + 1) % 4])
            oriented.append(add(f"ORIENTED_EDGE('',*,*,#{eid},{'.T.' if forward else '.F.'})"))
        edge_loop = add(f"EDGE_LOOP('',({','.join(f'#{o}' for o in oriented)}))")
        bound = add(f"FACE_OUTER_BOUND('',#{edge_loop},.T.)")
        origin = add(f"CARTESIAN_POINT('',({corners[loop[0]][0]:.4f},{corners[loop[0]][1]:.4f},{corners[loop[0]][2]:.4f}))")
        n = add(f"DIRECTION('',({normal[0]:.1f},{normal[1]:.1f},{normal[2]:.1f}))")
        ref_vec = (1.0, 0.0, 0.0) if normal[0] == 0 else (0.0, 1.0, 0.0)
        ref = add(f"DIRECTION('',({ref_vec[0]:.1f},{ref_vec[1]:.1f},{ref_vec[2]:.1f}))")
        axis = add(f"AXIS2_PLACEMENT_3D('',#{origin},#{n},#{ref})")
        plane = add(f"PLANE('',#{axis})")
        faces.append(add(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))

    shell = add(f"CLOSED_SHELL('',({','.join(f'#{f}' for f in faces)}))")
    brep = add(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")

    app_ctx = add("APPLICATION_CONTEXT('automotive design')")
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app_ctx})")
    prod_ctx = add(f"PRODUCT_CONTEXT('',#{app_ctx},'mechanical')")
    product = add(f"PRODUCT('{name}','{name}','',(#{prod_ctx}))")
    formation = add(f"PRODUCT_DEFINITION_FORMATION('','',#{product})")
    def_ctx = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app_ctx},'design')")
    definition = add(f"PRODUCT_DEFINITION('design','',#{formation},#{def_ctx})")
    shape = add(f"PRODUCT_DEFINITION_SHAPE('','',#{definition})")
    length = add("(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.))")
    angle = add("(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.))")
    solid = add("(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT())")
    uncertainty = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#{length},'distance_accuracy_value','')")
    context = add(
        f"(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{uncertainty})) "
        f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{length},#{angle},#{solid})) REPRESENTATION_CONTEXT('',''))"
    )
    o = add("CARTESIAN_POINT('',(0.,0.,0.))")
    z = add("DIRECTION('',(0.,0.,1.))")
    x = add("DIRECTION('',(1.,0.,0.))")
    placement = add(f"AXIS2_PLACEMENT_3D('',#{o},#{z},#{x})")
    rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',(#{brep},#{placement}),#{context})")
    add(f"SHAPE_DEFINITION_REPRESENTATION(#{shape},#{rep})")

    data = "\n".join(f"#{i}={text};" for i, text in enumerate(lines, start=1))
    return (
        "ISO-10303-21;\nHEADER;\n"
        f"FILE_DESCRIPTION(('{name} simplified body'),'2;1');\n"
        f"FILE_NAME('{name}.step','2026-12-05T00:00:00',(''),(''),'PID Payloads','make_example_step.py','');\n"
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\n"
        f"DATA;\n{data}\nENDSEC;\nEND-ISO-10303-21;\n"
    )


if __name__ == "__main__":
    OUT.write_text(box_step("gp2y0a21", SIZE))
    print("wrote", OUT)
