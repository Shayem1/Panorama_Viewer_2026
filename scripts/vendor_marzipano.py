import os, shutil
src = os.path.join("research", "node_modules", "marzipano", "dist", "marzipano.js")
dst_dir = os.path.join("webroot", "app", "lib")
os.makedirs(dst_dir, exist_ok=True)
shutil.copyfile(src, os.path.join(dst_dir, "marzipano.js"))
print("vendored", src)
