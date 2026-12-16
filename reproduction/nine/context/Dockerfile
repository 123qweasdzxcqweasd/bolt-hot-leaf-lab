FROM bolt-course:hot-leaf-20261212
WORKDIR /project
LABEL io.bolt-lab.nine.runner="77fbcd4e87d703b76d9eca5783ba633138173e738d05b24ab4dc4783d53adbd2"
COPY reproduce_nine.py /project/reproduce_nine.py
RUN python3 -c "import reproduce_nine as nine; nine.prebuild()"
ENTRYPOINT ["python3","-u","/project/reproduce_nine.py"]
CMD []
