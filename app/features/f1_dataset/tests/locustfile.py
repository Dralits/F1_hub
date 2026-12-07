from locust import HttpUser, TaskSet, between, task

from splent_framework.environment.host import get_host_for_locust_testing


class F1DatasetBehavior(TaskSet):
    @task
    def index(self):
        response = self.client.get("/f1_dataset")
        if response.status_code != 200:
            print(f"F1Dataset index failed: {response.status_code}")


class F1DatasetUser(HttpUser):
    tasks = [F1DatasetBehavior]
    wait_time = between(5, 9)
    host = get_host_for_locust_testing()
