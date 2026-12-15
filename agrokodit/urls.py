"""agrokodit URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path
from administracion.login_views import LoginAgroKODIT
from django.contrib.auth.views import LogoutView
from django.views.decorators.http import require_POST

urlpatterns = [
    path('accounts/login/', LoginAgroKODIT.as_view(), name='login'),
    path('accounts/logout/', require_POST(LogoutView.as_view()), name='logout'),
    path('admin/', admin.site.urls),
    path('', include('administracion.urls')),

    # -- Esta linea es para encender la seguridad de django
    path('accounts/', include('django.contrib.auth.urls'))
]
