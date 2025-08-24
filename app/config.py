import os

# Get the Redis host from an environment variable.
# Default to 'localhost' if the variable is not set.
REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')

BROKER_URL = f'redis://{REDIS_HOST}:6379/0'
CELERY_RESULT_BACKEND = f'redis://{REDIS_HOST}:6379/0'