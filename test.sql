# Query 1: List all Vietnamese provinces
PREFIX vdbpo: <http://vi.dbpedia.org/ontology/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT ?province ?label WHERE {
    ?province rdf:type vdbpo:VietnameseProvince .
    ?province rdfs:label ?label .
    FILTER(lang(?label) = 'vi')
}
ORDER BY ?label

# Query 2: Find historical figures with birth and death dates
SELECT ?person ?name ?birthDate ?deathDate WHERE {
    ?person rdf:type vdbpo:VietnameseHistoricalPerson .
    ?person rdfs:label ?name .
    OPTIONAL { ?person dbp:birthDate ?birthDate }
    OPTIONAL { ?person dbp:deathDate ?deathDate }
    FILTER(lang(?name) = 'vi')
}

# Query 3: Cross-lingual linking query
SELECT ?vietnamese ?vietnameseLabel ?english WHERE {
    ?vietnamese owl:sameAs ?english .
    ?vietnamese rdfs:label ?vietnameseLabel .
    FILTER(STRSTARTS(STR(?english), "http://dbpedia.org/resource/"))
    FILTER(lang(?vietnameseLabel) = 'vi')
}
LIMIT 100

# Query 4: Geographic entities with coordinates
SELECT ?place ?label ?lat ?long WHERE {
    ?place geo:lat ?lat .
    ?place geo:long ?long .
    ?place rdfs:label ?label .
    FILTER(lang(?label) = 'vi')
}
LIMIT 50

# Query 5: Vietnamese cuisine items
PREFIX vdbpo: <http://vi.dbpedia.org/ontology/>

SELECT ?dish ?name ?description WHERE {
    ?dish rdf:type vdbpo:VietnameseCuisine .
    ?dish rdfs:label ?name .
    OPTIONAL { ?dish rdfs:comment ?description }
    FILTER(lang(?name) = 'vi')
}