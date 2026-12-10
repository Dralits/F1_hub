from locust import HttpUser, TaskSet, between, task

from splent_framework.environment.host import get_host_for_locust_testing


class F1DatasetBehavior(TaskSet):
    @task
    def upload_page(self):
        # Anonymous: the upload page answers with the login page it redirects to.
        response = self.client.get("/f1_dataset/upload")
        if response.status_code != 200:
            print(f"F1Dataset upload page failed: {response.status_code}")


class F1DatasetUser(HttpUser):
    tasks = [F1DatasetBehavior]
    wait_time = between(5, 9)
    host = get_host_for_locust_testing()
