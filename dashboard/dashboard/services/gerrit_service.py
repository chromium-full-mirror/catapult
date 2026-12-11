# Copyright 2017 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.
"""Functions for interfacing with Gerrit, a web-based code review tool for Git.

API doc: https://gerrit-review.googlesource.com/Documentation/rest-api.html
"""
from __future__ import print_function
from __future__ import division
from __future__ import absolute_import

import logging
import re
import urllib.parse

from dashboard.services import request

GERRIT_SCOPE = 'https://www.googleapis.com/auth/gerritcodereview'

NotFoundError = request.NotFoundError

# Requests to Gerrit are sent with the service account's credentials, so they
# must only go to Gerrit hosts.
_GERRIT_HOST_RE = re.compile(
    r'[a-z0-9]+(?:-[a-z0-9]+)*-review\.googlesource\.com', re.ASCII)
_CORP_HOST_SUFFIX = '.git.corp.google.com'


def NormalizeServerUrl(server_url):
  """Returns the canonical URL of a Gerrit server on googlesource.com.

  Args:
    server_url: A Gerrit server URL, for example
      https://chromium-review.googlesource.com. A *.git.corp.google.com host
      is mapped to the matching *.googlesource.com host.

  Returns:
    The server URL in the form 'https://<name>-review.googlesource.com'.

  Raises:
    ValueError: The URL is not ASCII or https, has a user, port, path, query
      or fragment, or the host is not a *-review.googlesource.com host.
  """
  server_url = str(server_url)
  if not server_url.isascii():
    raise ValueError('Invalid Gerrit server: %r' % (server_url,))
  parts = urllib.parse.urlsplit(server_url)
  host = parts.hostname or ''
  if (parts.scheme != 'https' or parts.netloc.lower() != host
      or parts.path not in ('', '/') or parts.query or parts.fragment):
    raise ValueError('Invalid Gerrit server: %r' % (server_url,))
  if host.endswith(_CORP_HOST_SUFFIX):
    host = host[:-len(_CORP_HOST_SUFFIX)] + '.googlesource.com'
  if not _GERRIT_HOST_RE.fullmatch(host):
    raise ValueError('Invalid Gerrit server: %r' % (server_url,))
  return 'https://' + host


def GetChange(server_url, change_id, fields=None):
  server_url = NormalizeServerUrl(server_url)
  url = '%s/changes/%s' % (server_url, change_id)
  return request.RequestJson(url, use_auth=True, scope=GERRIT_SCOPE, o=fields)


def PostChangeComment(server_url, change_id, comment):
  server_url = NormalizeServerUrl(server_url)
  url = '%s/a/changes/%s/revisions/current/review' % (server_url, change_id)
  request.Request(
      url,
      method='POST',
      body=comment,
      use_cache=False,
      use_auth=True,
      scope=GERRIT_SCOPE)


def GetCommitRevision(server_url, change_id, revision):
  """Get the commit message for a specific revision of a Gerrit change.
  More details about the API can be found at
  https://gerrit-review.googlesource.com/Documentation/rest-api-changes.html#get-commit

  Args:
    server_url: URL of the Gerrit server.
    change_id: The numeric ID of the Gerrit change.
    revision: The numeric ID of the revision (patchset) to retrieve,
                    or 'current' for the latest.

  Returns:
    The commit message for the specified revision, or an empty string if not found.
  """
  server_url = NormalizeServerUrl(server_url)
  url = '%s/a/changes/%s/revisions/%s/commit' % (server_url, change_id,
                                                 revision)
  response = request.RequestJson(url, use_auth=True, scope=GERRIT_SCOPE)
  logging.debug('[TryJobPatch] GetCurrentCommit response: %s', response)
  return response.get('message', '')


def GetFileList(server_url, change_id, revision):
  """Get the list of files for a specific revision of a Gerrit change.
  More details about the API can be found at
  https://gerrit-review.googlesource.com/Documentation/rest-api-changes.html#list-files

  Args:
    server_url: URL of the Gerrit server.
    change_id: The numeric ID of the Gerrit change.
    revision: The numeric ID of the revision (patchset) to retrieve,
                    or 'current' for the latest.

  Returns:
    A dictionary mapping file paths to FileInfo entities.
  """
  server_url = NormalizeServerUrl(server_url)
  url = '%s/a/changes/%s/revisions/%s/files' % (server_url, change_id, revision)
  response = request.RequestJson(url, use_auth=True, scope=GERRIT_SCOPE)
  logging.debug('[TryJobPatch] GetFileList response: %s', response)
  return response


def GetFileDiff(server_url, change_id, revision, file_id):
  """Get the diff for a specific file in a specific revision of a Gerrit change.
  More details about the API can be found at
  https://gerrit-review.googlesource.com/Documentation/rest-api-changes.html#get-file-diff

  Args:
    server_url: URL of the Gerrit server.
    change_id: The numeric ID of the Gerrit change.
    revision: The numeric ID of the revision (patchset) to retrieve,
                    or 'current' for the latest.
    file_id: The path of the file to retrieve the diff for.

  Returns:
    A list of diff content for the specified file, or an empty list if not found.
  """
  server_url = NormalizeServerUrl(server_url)
  url = '%s/a/changes/%s/revisions/%s/files/%s/diff' % (
      server_url, change_id, revision, urllib.parse.quote_plus(file_id))
  response = request.RequestJson(url, use_auth=True, scope=GERRIT_SCOPE)
  logging.debug('[TryJobPatch] GetFileDiff response: %s', response)
  return response.get('content', [])
