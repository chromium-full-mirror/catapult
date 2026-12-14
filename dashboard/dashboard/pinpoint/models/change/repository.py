# Copyright 2017 The Chromium Authors. All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file.

from __future__ import print_function
from __future__ import division
from __future__ import absolute_import

import logging
import re
import six
import six.moves.urllib.parse

from google.appengine.ext import ndb

_ALLOWED_HOST_SUFFIX = '.googlesource.com'
_HOST_LABEL_RE = re.compile(r'^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$')


class RepositoryNameCollisionError(AssertionError):
  """Raised when adding a repository whose short name is already in use."""


def IsAllowedRepositoryUrl(url):
  """Returns True if Pinpoint may register and fetch from this repository URL.

  Pinpoint sends authenticated Gitiles requests to repository URLs, so only
  https URLs on a googlesource.com host, with no user info, port, query,
  fragment or escapes, are accepted.
  """
  if not isinstance(url, six.string_types) or not url:
    return False
  if any(ord(c) <= 0x20 or ord(c) >= 0x7f or c in '\\?#%;' for c in url):
    return False
  try:
    parsed = six.moves.urllib.parse.urlsplit(url)
    host = parsed.hostname
  except ValueError:
    return False
  if parsed.scheme != 'https' or not host or parsed.netloc.lower() != host:
    return False
  if not host.endswith(_ALLOWED_HOST_SUFFIX):
    return False
  if not all(_HOST_LABEL_RE.match(label) for label in host.split('.')):
    return False
  segments = parsed.path.rstrip('/').split('/')[1:]
  return bool(segments) and all(
      seg and seg not in ('.', '..') for seg in segments)


@ndb.transactional(propagation=ndb.TransactionOptions.INDEPENDENT, retries=10)
def RepositoryUrl(name):
  """Returns the URL of a repository, given its short name.

  If a repository moved locations or has multiple locations, a repository can
  have multiple URLs. The returned URL should be the current canonical one.

  Args:
    name: The short name of the repository.

  Returns:
    A URL string, not including '.git'.

  Raises:
    KeyError: The name is unknown, or its stored URL is not allowed.
  """
  repository = ndb.Key(Repository, name).get()
  if not repository:
    raise KeyError('Unknown repository name: ' + name)
  url = repository.urls[0]
  if not IsAllowedRepositoryUrl(url):
    logging.error('Repository %s has a URL that is not allowed: %s', name, url)
    raise KeyError('Repository URL is not allowed: ' + name)
  return url


def NormalizeRepositoryUrl(url):
  """Strips trailing '/' and '.git' and lowercases the scheme and host."""
  if not isinstance(url, six.string_types):
    return url
  url = url.rstrip('/')
  if url.endswith('.git'):
    url = url[:-4].rstrip('/')
  try:
    parsed = six.moves.urllib.parse.urlsplit(url)
  except ValueError:
    return url
  if parsed.scheme and parsed.netloc:
    return six.moves.urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc.lower(), parsed.path, parsed.query,
         parsed.fragment))
  return url


def RepositoryName(url, add_if_missing=False):
  """Returns the short repository name, given its URL.

  By default, the short repository name is the last part of the URL.
  E.g. "https://chromium.googlesource.com/v8/v8": "v8"
  In some cases this is ambiguous, so the names can be manually adjusted.
  E.g. "../chromium/src": "chromium" and "../breakpad/breakpad/src": "breakpad"

  If a repository moved locations or has multiple locations, multiple URLs can
  map to the same name. This should only be done if they are exact mirrors and
  have the same git hashes.
  "https://webrtc.googlesource.com/src": "webrtc"
  "https://webrtc.googlesource.com/src/webrtc": "old_webrtc"
  "https://chromium.googlesource.com/external/webrtc/trunk/webrtc": "old_webrtc"

  Internally, all repositories are stored by short name, which always maps to
  the current canonical URL, so old URLs are automatically "upconverted".

  Args:
    url: The repository URL.
    add_if_missing: If True, also attempts to add the URL to the database with
      the default name mapping. Throws an exception if there's a name collision.

  Returns:
    The short name as a string.

  Raises:
    RepositoryNameCollisionError: add_if_missing is True and there's a name
      collision.
    KeyError: add_if_missing is False and the URL is unknown.
    ValueError: add_if_missing is True and the URL is not allowed.
  """
  url = NormalizeRepositoryUrl(url)

  if add_if_missing and not IsAllowedRepositoryUrl(url):
    raise ValueError('Repository URL is not allowed: %s' % url)

  repositories = Repository.query(Repository.urls == url).fetch()
  if repositories:
    return repositories[0].key.id()

  if add_if_missing:
    return _AddRepository(url)

  raise KeyError('Unknown repository URL: %s' % url)


@ndb.transactional(propagation=ndb.TransactionOptions.INDEPENDENT, retries=10)
def _AddRepository(url):
  """Add a repository URL to the database with the default name mapping.

  The default short repository name is the last part of the URL. An existing
  repository is never remapped to a different URL.

  Returns:
    The short repository name.

  Raises:
    RepositoryNameCollisionError: The default name is already in the database.
    ValueError: The URL is not allowed.
  """
  if not IsAllowedRepositoryUrl(url):
    raise ValueError('Repository URL is not allowed: %s' % url)

  name = url.split('/')[-1]

  repository = ndb.Key(Repository, name).get()
  if repository:
    if url in repository.urls:
      return name
    raise RepositoryNameCollisionError(
        "Attempted to add a repository that's already in the "
        'Datastore: %s: %s' % (name, url))

  Repository(id=name, urls=[url]).put()
  return name


class Repository(ndb.Model):
  _use_memcache = True
  _use_cache = True
  _memcache_timeout = 60 * 60 * 24 * 7  # 7 days worth of caching.
  urls = ndb.StringProperty(repeated=True)
