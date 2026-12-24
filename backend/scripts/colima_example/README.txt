Colima example for Titan3D: terrain, material map and scenario.

Files
  colima-dem.tif       Terrain, 900 x 900 pixels of 5 m, WGS 84 / UTM zone 13N (EPSG:32613)
  colima-material.tif  Material map on the same pixels: 1 above 2,900 m, 2 from 2,500 to 2,900 m, 3 below
  colima.yaml          Scenario: 30 m high cylinder with 55 m radius, Coulomb friction, 60 s

The material map is a made-up test map. Its classes are elevation bands, not geology, and its
friction angles are those of Titan2D's own material map example, not calibrated for Colima.
Do not use the results for hazard assessment.

In the app
  Open Examples and choose "Coulomb with a material map". The app downloads these files itself.
  Without internet, upload colima-dem.tif under Setup > Terrain, colima-material.tif under
  Setup > Material, then load colima.yaml with "Load config" and select the terrain again.

On the command line
  titan3d run --config colima.yaml --dem colima-dem.tif --material colima-material.tif

Source
  colima-dem.tif is an unchanged copy of colimafinemini.geotiff from Titan2D
  (https://github.com/TITAN2D/titan2d, revision b86f17412fe4dd180c2125eabd85bf6554328a79),
  by the Geophysical Mass Flow Group, University at Buffalo. Its licence is in titan2d-COPYING.txt.
  The material map and scenario were made for Titan3D. This is not an official Titan2D package.
