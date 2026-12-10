// This file is responsible for creating the connector and search config objects
// that are used by the Search component to interact with the Elasticsearch API.

import ElasticsearchAPIConnector from "@elastic/search-ui-elasticsearch-connector";
import { getConfig } from "../config/config-helper";
import { createConfig } from "../config/Config";
import { resolveQuery } from "./Query";
import filterRegistry from './FilterRegistry';
import { rerankResults } from './Reranking';
import { createGroupedSearch } from './GroupedSearch';
import { createFusedSearch, createPreparedSearch } from './FusedSearch';
import { embeddingService } from './EmbeddingService';

// Debug: Log filter count at module load time
console.log(`[Connector] Module loaded - Filter count: ${filterRegistry.getFilterCount()}`);
filterRegistry.listFilters();

export const createConnector = (paramsRef) => {
  const {
    indexName,
    vectorFields,
    nestedVectorFields,
    embeddingModel,
    searchFields
  } = getConfig();
  const host = `${window.location.protocol}//${window.location.host}/elasticsearch`;

  const knnPostProcess = (requestBody, requestState) => {
    // Search UI includes snippet fields in _source as well. Keep full source text
    // and vectors on the server; the preview fetches its one document on demand.
    requestBody._source = {
      ...requestBody._source,
      excludes: ["text", "text_full", "llm_image_text", "*_vector", "*.vector"]
    };
    requestBody.highlight = {
      encoder: "html",
      fields: { text_full: { fragment_size: 240, number_of_fragments: 2, no_match_size: 0 } }
    };
    // Debug: Log filter count at post-process time
    console.log(`[Connector] Post-processing - Filter count: ${filterRegistry.getFilterCount()}`);
    filterRegistry.listFilters();

    // Make sure any requested sorting is applied, the default is just by _score:
    if (requestState.sortField && requestState.sortField !== "") {
        requestBody.sort[0] = {
            [requestState.sortField]: requestState.sortDirection
        };
    }

    // Resolve score/date ties consistently while browsing the live index.
    requestBody.sort = [...(requestBody.sort || [{ _score: 'desc' }]),
      { id: { order: 'asc', missing: '_last' } }, { _doc: 'asc' }];

    // If no search term is provided, return the request body as is
    if (!requestState.searchTerm) {
      // Apply any registered filters from our FilterRegistry service
      requestBody = filterRegistry.applyFilters(requestBody);
      return requestBody;
    }

    // Otherwise, resolve the query based on the search term
    resolveQuery(
        requestState,
        requestBody,
        searchFields,
        paramsRef,
        vectorFields,
        nestedVectorFields,
        embeddingModel
    );

    // Apply any registered filters from our FilterRegistry service
    requestBody = filterRegistry.applyFilters(requestBody);

    if (requestState._archiveRetrieval === 'lexical') delete requestBody.knn;
    if (['semantic', 'metadata'].includes(requestState._archiveRetrieval)) {
      requestBody.knn = requestBody.knn.filter(branch => branch.field === 'text.vector');
      if (!requestBody.knn.length) throw new Error('Source embeddings unavailable');
      if (requestState._archiveRetrieval === 'semantic') {
        delete requestBody.query;
        delete requestBody.aggs;
      } else {
        requestBody.size = 1;
        delete requestBody.highlight;
      }
    }

    return requestBody;
  };

  const connector = new ElasticsearchAPIConnector(
    {
      host,
      index: indexName
    },
    knnPostProcess
  );

  if (connector.onSearch) {
    const context = state => ({
      enabled: paramsRef.current.groupCaptures !== false,
      params: paramsRef.current,
      dateFilters: filterRegistry.applyFilters({}),
      embedding: embeddingService.getEmbedding(state.searchTerm, embeddingModel)
    });
    const retrieve = connector.onSearch.bind(connector);
    const grouped = createGroupedSearch(createFusedSearch((state, config) => {
      state._archiveProgress?.('searching');
      return retrieve(state, config);
    }, context), context,
      (query, results, progress) => {
        progress?.('reranking');
        return rerankResults(query, results, indexName);
      });
    connector.onSearch = createPreparedSearch(grouped, context,
      (query, options) => embeddingService.fetchEmbedding(query, embeddingModel, options));
  }
  return connector;
};

export const getSearchConfig = (paramsRef) => {
  const connector = createConnector(paramsRef);
  return createConfig(connector);
};

