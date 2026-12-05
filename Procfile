web: env/bin/gunicorn -b 0.0.0.0:8000 -w 4 -t 120 --chdir sites wsgi_statics:application
socketio: bench socketio
schedule: bench schedule
worker: bench worker 1>> logs/worker.log 2>> logs/worker.error.log
