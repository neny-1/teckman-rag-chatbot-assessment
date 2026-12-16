from .base import MongoRepository
from app.repositories.schemas import DataChunks
from app.core.enums.database import DataBaseEnum
from bson.objectid import ObjectId   
from pymongo import InsertOne 
from typing import Optional


class ChunkRepository(MongoRepository):

    def __init__(self, db_client:object):
        super().__init__(db_client)
        self.collection=self.db_client[DataBaseEnum.COLLECTION_CHUNK_NAME.value]

    # hnadle the async call to create an instance of the class
    @classmethod
    async def create_instance(cls,db_client:object):  
        instance = cls(db_client)  
        await instance.init_collection()
        return instance

    # create function for indexing 
    async def init_collection(self):
        all_collections = await self.db_client.list_collection_names()
        if DataBaseEnum.COLLECTION_CHUNK_NAME.value not in all_collections:  
            self.collection = self.db_client[DataBaseEnum.COLLECTION_CHUNK_NAME.value] 
            indexes = DataChunks.get_indexes()
            
            # loop over the indexes and create them in the database
            for index in indexes:
                await self.collection.create_index(  
                    index["key"],
                    name=index["name"],
                    unique=index['unique']
                )

    async def create_chunk(self,chunk:DataChunks)->DataChunks:
        result = await self.collection.insert_one(chunk.dict(by_alias=True,exclude_unset=True))
        chunk._id =result.inserted_id
        return chunk

    async def get_chunk(self,chunk_id:str)->Optional[DataChunks]:
        result = await self.collection.find_one({"_id": ObjectId(chunk_id)})
        if result is None:
            return None
        return DataChunks(**result)         
    
    # insert many chunks in the database
    async def insert_many_chunks(self,chunks:list,batch_size=100)->int:
        inserted_count = 0
        for i in range(0,len(chunks),batch_size):
            batch =chunks[i:i+batch_size] 

            operations=[
                InsertOne(chunk.dict(by_alias=True,exclude_unset=True))
                for chunk in batch      
            ]

            await self.collection.bulk_write(operations)
            inserted_count += len(operations)

        return inserted_count
    
    async def delete_chunks_by_project_id(self,project_id:ObjectId)->int:
        result = await self.collection.delete_many({
            "chunk_project_id": project_id
        })
        
        return result.deleted_count

    async def delete_chunks_by_asset_id(self, project_id: ObjectId, asset_id: ObjectId) -> int:
        result = await self.collection.delete_many({
            "chunk_project_id": project_id,
            "chunk_asset_id": asset_id,
        })
        return result.deleted_count

    async def count_chunks_by_asset(self, project_id: ObjectId) -> tuple[dict[str, int], int]:
        pipeline = [
            {"$match": {"chunk_project_id": project_id}},
            {"$group": {"_id": "$chunk_asset_id", "count": {"$sum": 1}}},
        ]
        counts: dict[str, int] = {}
        total = 0
        async for row in self.collection.aggregate(pipeline):
            count = int(row["count"])
            total += count
            if row["_id"] is not None:
                counts[str(row["_id"])] = count
        return counts, total
    
    async def get_project_chunks(self,project_id:ObjectId,page_num:int=1,page_size:int=50)->list:
        records = await self.collection.find({
            "chunk_project_id": project_id
        }).skip((page_num-1)*page_size).limit(page_size).to_list(length=None)
        
        # return the records as a list of DataChunks
        return [
            DataChunks(**chunk) 
            for chunk in records
            ]

    
