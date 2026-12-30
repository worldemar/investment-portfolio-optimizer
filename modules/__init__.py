# Cap BLAS worker threads before numpy is imported: on Windows OpenBLAS
# reserves per-thread arenas at load time, which inflates commit charge
# even though this pipeline only runs single-threaded elementwise ops.
# This must happen in the package __init__, before any submodule imports numpy.
import os

for _threads_var in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_threads_var, '1')
del _threads_var
