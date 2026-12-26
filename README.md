# glTF Core Package Check

Check the **staged release directory**, not the folder the model was exported
from. A glTF can point at separate geometry and textures, and a GLB can still
refer to external resources. This offline CLI reports every declared core
buffer and image by index. It identifies a missing or case-mismatched file,
a buffer that is shorter than its declaration, a GLB BIN, a data URI, and an
image backed by a buffer view (including an externally backed view).

Python 3.10+, no dependencies:

    python gltf_core_package_check.py release/models/model.gltf --root release
    python gltf_core_package_check.py release/model.glb --single-file
    python -m unittest discover -s tests -v

The default staged policy accepts local sidecars located inside the chosen
release root (the model's directory by default). Names are matched
case-sensitively. Plain relative URI paths may include percent encoding or
refer to parent directories within that root. The single-file policy rejects
all external sidecars, even when the files are present. A data-URI-only glTF
can satisfy the same policy; it does not have to be a GLB.

Exit 0 means the **core package policy** passed. Exit 1 indicates an unresolved
dependency or policy failure. Exit 2 flags malformed/unreadable input. Symlink
dependencies, remote URLs, query/fragment URI paths, and declared required
extensions are conservatively not certified. No network requests are made.

Not a glTF, image, or rendering validator: it checks metadata and file sizes,
not data-URI bytes, image signatures, buffer content, runtime URLs, renderer
behavior, or optional extension-defined dependencies. Use Khronos's
[glTF-Validator](https://github.com/KhronosGroup/glTF-Validator#command-line-tool)
for schema and resource integrity. For behavior of Meshopt decoder fallbacks
use [Meshopt Sidecar Audit](https://github.com/Aliciawque/meshopt-sidecar-audit).
See the [glTF specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)
for resource and GLB formats.

MIT license for this tool; third-party samples are not included.

## Independent fixture

Use Khronos's pinned
[BoxTextured variants](https://github.com/KhronosGroup/glTF-Sample-Assets/tree/e124e8d8d7330a5372bc2b4d00d39a4a9d7997ea/Models/BoxTextured)
under their original license. Test a local disposable copy of each variant:

| Input | Policy | Expected exit |
| --- | --- | ---: |
| glTF with the 840-byte external BIN and PNG | staged | 0 |
| same three files | single-file | 1 |
| GLB variant | single-file | 0 |
| glTF-Embedded variant | single-file | 0 |
| staged external glTF without its PNG | staged | 1 |
| staged external glTF with its BIN truncated to 839 bytes | staged | 1 |

These cases check package metadata, sizes and file presence, not rendering.
