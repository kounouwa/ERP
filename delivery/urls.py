from django.urls import path

from . import views

urlpatterns = [
    path("overview/", views.overview, name="delivery-overview"),
    path("options/", views.options, name="delivery-options"),
    path("portfolio/", views.portfolio, name="delivery-portfolio"),
    path("portfolio/<int:pk>/", views.project_detail, name="delivery-project-detail"),
    path("requirements/", views.requirement_list, name="delivery-requirements"),
    path("requirements/<int:pk>/", views.requirement_detail, name="delivery-requirement-detail"),
    path("topics/", views.topic_list, name="delivery-topics"),
    path("topics/<int:pk>/", views.topic_detail, name="delivery-topic-detail"),
    path("stories/", views.story_list, name="delivery-stories"),
    path("stories/<int:pk>/", views.story_detail, name="delivery-story-detail"),
    path("iterations/", views.iterations, name="delivery-iterations"),
    path("iterations/<int:pk>/", views.iteration_detail, name="delivery-iteration-detail"),
    path("systems/", views.systems, name="delivery-systems"),
    path("systems/<int:pk>/", views.system_detail, name="delivery-system-detail"),
    path("systems/<int:system_id>/versions/", views.versions, name="delivery-versions"),
    path("versions/<int:pk>/", views.version_detail, name="delivery-version-detail"),
    path("tasks/", views.tasks, name="delivery-tasks"),
    path("tasks/<int:pk>/", views.task_detail, name="delivery-task-detail"),
    path("comments/", views.comments, name="delivery-comments-create"),
    path("comments/list/", views.comments_list, name="delivery-comments-list"),
    path("notifications/", views.notifications, name="delivery-notifications"),
    path("activity/", views.activity, name="delivery-activity"),
    path("templates/", views.templates, name="delivery-templates"),
    path("templates/<int:pk>/", views.template_detail, name="delivery-template-detail"),
    path("nodes/<int:pk>/<str:action>/", views.node_action, name="delivery-node-action"),
]
