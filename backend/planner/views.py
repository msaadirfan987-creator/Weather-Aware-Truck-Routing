from django.http import JsonResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from . import geocoding
from .heatmap import build_heatmap
from .serializers import GeocodeSerializer, HeatmapSerializer, PlanSerializer
from .trip import plan_trip


def health(_request):
    return JsonResponse({"status": "ok"})


def validated(serializer_class, data) -> dict:
    serializer = serializer_class(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class GeocodeView(APIView):
    throttle_scope = "geocode"

    def get(self, request):
        query = validated(GeocodeSerializer, request.query_params)["q"]
        return Response({"places": geocoding.search(query)})


class PlanView(APIView):
    throttle_scope = "plan"

    def post(self, request):
        return Response(plan_trip(**validated(PlanSerializer, request.data)))


class HeatmapView(APIView):
    throttle_scope = "heatmap"

    def post(self, request):
        data = validated(HeatmapSerializer, request.data)
        return Response(build_heatmap(data["paths"], data["start"], data["load_lb"]))
