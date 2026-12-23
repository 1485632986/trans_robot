#!/usr/bin/env bash
docker logs dc-sim-core --since 4m 2>&1 | grep -iE 'crate|spawn_entity|Deleting entity' | head -8
