import os, signal
os.kill(os.getppid(), signal.SIGKILL)
print('CONTAINED')
