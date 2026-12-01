"""Seed North Pier fountain cells and labelled optical signatures."""
from random import Random


def seed(conn):
    conn.execute("INSERT INTO fountain_circuits VALUES ('FOUNT-NORTH','北埠花池回水一组') ON CONFLICT DO NOTHING")
    conn.execute("INSERT INTO return_cells VALUES ('FOUNT-NORTH','CELL-1','MARK-NW1',220),"
                 "('FOUNT-NORTH','CELL-2','MARK-NW2',160) ON CONFLICT DO NOTHING")
    rng=Random(4809)
    ranges={"leaf":((.22,.42),(.15,.34),(.20,.31),(.57,.80),(.53,.80)),
            "shadow":((.12,.31),(.05,.23),(.18,.33),(.18,.36),(.06,.23))}
    # Six physical sources per class, six spectra collected at each source.
    # The group is the unit that stays intact on one side of the acceptance split.
    examples=[(f"CAL-{label.upper()}-{i:02}",
              *(rng.uniform(*range_) for range_ in bounds),
              label,
              f"SRC-{label.upper()}-{(i-1)//6+1:02d}")
              for label,bounds in ranges.items() for i in range(1,37)]
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO spectral_examples"
            " (code,vertical,horizontal,red,nir,roughness,class,source_group)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            examples)
