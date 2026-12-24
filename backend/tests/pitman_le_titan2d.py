# Executed by the official Titan2D 4.2.0 embedded Python interpreter.
# Match the native two-phase Colima release, with a shared time/output schedule.
sim = TitanSimulation(overwrite_output=True)  # noqa: F821
sim.setGIS(
    gis_format="GIS_GRASS",
    gis_main="/dem",
    gis_sub="colimacoarse",
    gis_mapset="PERMANENT",
    gis_map="colima",
)
sim.setScale(length_scale=4000.0, gravity_scale=9.8)
sim.setNumProp(AMR=True, number_of_cells_across_axis=16, order="First")
sim.setMatModel(model="TwoPhases-Pitman-Le", int_frict=37.0, bed_frict=27.0)
sim.addPile(
    pile_type="Paraboloid",
    height=30.0,
    center=[644956.0, 2157970.0],
    radii=[55.0, 55.0],
    orientation=0.0,
    Vmagnitude=0.0,
    Vdirection=0.0,
    vol_fract=0.7,
)
sim.setTimeProps(max_iter=100000, max_time=150.0)
sim.setTimeSeriesOutput(vizoutput="xdmf", dtime=1.0)
sim.setRestartOutput(
    enabled=True,
    dtime=1.0,
    keep_all=True,
    keep_redundant_data=False,
    output_prefix="restart",
)
sim.run()
