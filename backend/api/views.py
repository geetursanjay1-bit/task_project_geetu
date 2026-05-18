from rest_framework import generics, permissions, status
from rest_framework.response import Response
from django.db.models import Count
from django.utils import timezone
from django.contrib.auth.models import User
from .models import Project, TeamMember, Task
from .serializers import (
    RegisterSerializer,
    ProjectSerializer,
    TeamMemberSerializer,
    TaskSerializer,
    UserSerializer
)

class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterSerializer

class UserListView(generics.ListAPIView):
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]

class ProjectListCreateView(generics.ListCreateAPIView):
    serializer_class = ProjectSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return Project.objects.filter(members__user=user).distinct()

    def perform_create(self, serializer):
        project = serializer.save(created_by=self.request.user)
        TeamMember.objects.create(user=self.request.user, project=project, role='ADMIN')

class ProjectDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = ProjectSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return Project.objects.filter(members__user=user).distinct()

    def perform_update(self, serializer):
        project = self.get_object()
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only admins can update the project.")
        serializer.save()

    def perform_destroy(self, instance):
        member = TeamMember.objects.filter(user=self.request.user, project=instance).first()
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only admins can delete the project.")
        instance.delete()

class TaskListCreateView(generics.ListCreateAPIView):
    serializer_class = TaskSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return Task.objects.filter(project__members__user=user).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data['project']
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("You must be an admin of the project to create tasks.")
        serializer.save()

class TaskDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TaskSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return Task.objects.filter(project__members__user=user).distinct()

    def perform_update(self, serializer):
        task = self.get_object()
        project = task.project
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()

        if not member:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("You are not a member of this project.")

        if member.role == 'MEMBER':
            # Members can only update tasks assigned to them
            if task.assigned_to != self.request.user:
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied("Members can only update their assigned tasks.")

            # Members cannot reassign tasks
            next_assigned_to = serializer.validated_data.get('assigned_to', task.assigned_to)
            if next_assigned_to != task.assigned_to:
                from rest_framework.exceptions import PermissionDenied
                raise PermissionDenied("Members cannot change the assigned user of a task.")

        serializer.save()

    def perform_destroy(self, instance):
        project = instance.project
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()
        
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only admins can delete tasks.")
            
        instance.delete()

class TeamMemberListCreateView(generics.ListCreateAPIView):
    serializer_class = TeamMemberSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        project_id = self.request.query_params.get('project_id')
        if project_id:
            return TeamMember.objects.filter(project_id=project_id)
        return TeamMember.objects.filter(project__members__user=self.request.user).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data['project']
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("You must be an admin to add members.")
        serializer.save()

class TeamMemberDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = TeamMemberSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        return TeamMember.objects.filter(project__members__user=user).distinct()

    def perform_destroy(self, instance):
        project = instance.project
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()
        
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only admins can remove members.")
        if instance.role == 'ADMIN' and TeamMember.objects.filter(project=project, role='ADMIN').count() == 1:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Cannot remove the last admin of the project.")
        instance.delete()

    def perform_update(self, serializer):
        project = self.get_object().project
        member = TeamMember.objects.filter(user=self.request.user, project=project).first()
        if not member or member.role != 'ADMIN':
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Only admins can update members.")
        serializer.save()


class DashboardView(generics.GenericAPIView):
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return Task.objects.filter(project__members__user=self.request.user).distinct()

    def get(self, request, *args, **kwargs):
        today = timezone.now().date()
        tasks_qs = self.get_queryset()

        total_tasks = tasks_qs.count()

        tasks_by_status = (
            tasks_qs.values('status')
            .annotate(count=Count('id'))
            .order_by()
        )
        tasks_by_status_dict = {row['status']: row['count'] for row in tasks_by_status}

        # Tasks per user (only for assigned tasks)
        tasks_per_user = (
            tasks_qs.filter(assigned_to__isnull=False)
            .values('assigned_to__id', 'assigned_to__username')
            .annotate(count=Count('id'))
            .order_by('-count')
        )
        tasks_per_user_list = [
            {
                'user_id': row['assigned_to__id'],
                'username': row['assigned_to__username'],
                'count': row['count'],
            }
            for row in tasks_per_user
        ]

        overdue_tasks = tasks_qs.filter(due_date__lt=today).exclude(status='DONE').count()

        return Response({
            'total_tasks': total_tasks,
            'tasks_by_status': tasks_by_status_dict,
            'tasks_per_user': tasks_per_user_list,
            'overdue_tasks': overdue_tasks,
        })
